#!/usr/bin/env python3
"""Tatsuki's Desk — Floating words: words to learn pop up one by one at random spots on the screen, then fade.

Every few minutes (2 by default) one surface — the Desk page, the Transcribe page or Chrome (the Site Timer
extension) — asks GET /api/floatcards/next. The server keeps ONE clock for all of them: the first surface that asks
once the gap has passed gets the words: `groups` popups (4) of `count` words (3) = 12 by default and the others get nothing, so the same words never show in
three places. A surface only asks while it is in front and visible. Surfaces: the Desk page, Transcribe, Chrome
(Site Timer) and the Mac app TatsukiWords (desk/app/floatwords.swift: over every other app and the desktop).

- Words come from the Desk's `cards` (Reader, Translate, lessons; the place before Anki). Nothing is copied:
  this module keeps only its own small notes per card id in desk/data/floatcards/words.json.
- Order: words he pressed OK on whose time has come -> cards whose FSRS review is due -> the rest, least
  recently shown first. A card needs a meaning. The words are dealt to the languages in turn (the language shown
  longest ago first, then round and round), so a big deck (Esperanto) does not crowd out the rest and the 3 words
  of one popup are in 3 languages when there are 3.
- Every 3rd round (CHEER_EVERY) also carries a short note of praise: words met today and this month, OKs today.
- Recall first: a popup shows the word and its IPA; the meaning stays hidden until he taps it (never by itself).
- Every word shows IPA, its part of speech, a short English definition (the first tap, like an English-English
  dictionary) and a Japanese meaning (the second tap). Esperanto and Toki Pona IPA comes from their spelling rules (ipa_for);
  English, Russian, Serbian... IPA and missing Japanese are asked of Claude (Haiku, through Max) 40 words at a time
  by fill_pass and kept in desk/data/floatcards/fill.json, with the definition and part of speech for every word. Only the word, its language and its meanings are sent.
- OK = "I want to learn this": it comes back after 10 min, 1 h, 4 h, 1 day, 3 days, 7 days, then goes back to
  the ordinary order. Got it = never float again. Doing nothing = it fades; the same word waits 6 hours.
- The cards' own FSRS state and Anki are never changed (Anki is where the real reviews happen).
- Quiet: from bedtime (21:30 by default, desk/bedtime.py) until 4:30 on this Mac's clock, and during a
  Google Meet or Zoom call (in_call, 2026-12-27: those are work). Recordings, lessons and other calls do not stop
  the words. The pages themselves stay quiet during Study Focus full screen, an open dialog or the AI mini window.
- Nothing else is sent anywhere.

  python3 desk/floatcards.py status    settings, today's counts, what the next round would be (changes nothing)
"""
import json
import os
import re
import urllib.error
import urllib.request
import random
import subprocess
import sys
import threading
import time
import unicodedata
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
DIR = os.environ.get("FLOATCARDS_DIR") or os.path.join(DATA, "floatcards")

DEFAULTS = {"on": True, "every": 2, "count": 3, "groups": 4, "seconds": 60, "langs": []}
EVERY = (1, 2, 3, 5, 10, 15, 30, 60, 120)  # minutes between rounds
SECONDS = (8, 10, 15, 20, 30, 45, 60, 90)
GROUPS = (1, 2, 3, 4, 5, 6, 7, 8)  # popups in one round  # how long a round stays on screen
STEPS = (10 * 60, 3600, 4 * 3600, 86400, 3 * 86400, 7 * 86400, 21 * 86400, 60 * 86400)  # when the word comes back, in seconds
# How well he knows a word, from his own answer (the 4 buttons):
#   know   = I know it, 100%           -> never again
#   mostly = I know it, but not surely -> starts at 3 days
#   seen   = seen it, forgot the meaning -> starts at 4 hours
#   new    = never met it              -> starts at 10 minutes (spaced repetition from the bottom)
# A word that comes back is graded again: "mostly" climbs one step, "seen" drops back to 4 hours at most, "new" starts over.
GRADES = ("new", "seen", "mostly", "know")
LEARNED = ("known", "done")  # Know it, or climbed every step: learned, never floats again
GRADE_BASE = {"new": 0, "seen": 2, "mostly": 4}
COOLDOWN = 2 * 3600  # a word shown and left alone waits this long
SLACK = 5  # a surface that asks a few seconds early still gets the round
UNTIL = 4 * 60 + 30  # the night ends at 4:30 (the same as bedtime.py)
CALL_SITES = ("meet.google.com", "zoom.us")  # the calls that keep the words away
LESSON_SITES = ("nativecamp.net",)  # in front: the browser's microphone is a lesson, not the call before it
BROWSERS = ("com.google.Chrome", "com.brave.Browser", "com.apple.Safari", "com.apple.WebKit", "com.microsoft.edgemac",
            "company.thebrowser.", "org.mozilla.firefox")
MIC_BIN = os.path.expanduser("~/Applications/TatsukiMeetWatch.app/Contents/MacOS/TatsukiMeetWatch")
SURFACES = ("desk", "transcribe", "chrome", "mac", "phone")
CHEER_EVERY = 3  # every 3rd round ends with a note of praise
_lock = threading.Lock()


def now_ms():
    return int(time.time() * 1000)


# ---------- files ----------

def _path(name):
    return os.path.join(DIR, name)


def _read(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(name, value):
    os.makedirs(DIR, exist_ok=True)
    tmp = _path(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(tmp, _path(name))


def _log(card_id, act, surface="", now=None):
    os.makedirs(DIR, exist_ok=True)
    with open(_path("log.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now or now_ms(), "card": card_id, "act": act, "surface": surface}) + "\n")


# ---------- settings ----------

def clean_settings(raw, base=None):
    out = dict(base or DEFAULTS)
    raw = raw if isinstance(raw, dict) else {}
    if isinstance(raw.get("on"), bool):
        out["on"] = raw["on"]
    for key, allowed in (("every", EVERY), ("seconds", SECONDS), ("count", (1, 2, 3, 4, 5, 6)), ("groups", GROUPS)):
        v = raw.get(key)
        if v in allowed and not isinstance(v, bool):
            out[key] = v
    if isinstance(raw.get("langs"), list):
        out["langs"] = sorted({str(x)[:8] for x in raw["langs"] if isinstance(x, str) and x.strip()})[:30]
    return out


def settings():
    return clean_settings(_read("settings.json", {}))


def put_settings(rec):
    with _lock:
        s = clean_settings(rec, settings())
        _write("settings.json", s)
    return s


# ---------- quiet times ----------

def bedtime_at():
    try:
        import bedtime
        return bedtime.settings().get("at", 21 * 60 + 30)
    except Exception:
        return 21 * 60 + 30


def is_night(dt, at=None):
    at = bedtime_at() if at is None else at
    minute = dt.hour * 60 + dt.minute
    if at > UNTIL:
        return minute >= at or minute < UNTIL
    return at <= minute < UNTIL


def mic_apps():
    """Bundle ids using the microphone now (TatsukiMeetWatch who: needs no permission). Empty when it cannot say."""
    try:
        r = subprocess.run([MIC_BIN, "who"], capture_output=True, text=True, timeout=5)
        return [str(u.get("bundle") or "") for u in json.loads(r.stdout).get("users") or []]
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return []


def zoom_meeting():
    """The Zoom app runs its helper CptHost only while it is in a meeting (also with the microphone off)."""
    try:
        return subprocess.run(["/usr/bin/pgrep", "-x", "CptHost"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def front_hosts(now):
    """The browser's front sites in the last 2 minutes, newest first (Tab Watch writes one line a minute)."""
    t = now / 1000
    p = os.path.join(DATA, "screentime", "tabs", time.strftime("%Y-%m-%d", time.localtime(t)) + ".log")
    try:
        if t - os.path.getmtime(p) > 150:
            return []
        with open(p, encoding="utf-8") as f:
            lines = f.read().splitlines()[-2:]
    except OSError:
        return []
    return [x.strip().split(" ")[-1].lower() for x in reversed(lines) if x.strip()]


def _on(host, sites):
    return any(host == h or host.endswith("." + h) for h in sites)


def call_now(was, hosts, mics, zoom):
    """Is this a Meet or Zoom call? `was` = it was one at the last look: looking at another tab does not end a call
    while the browser still uses the microphone."""
    if zoom or any(b.startswith("us.zoom.") for b in mics):
        return True
    if hosts and _on(hosts[0], LESSON_SITES):
        return False
    if any(_on(h, CALL_SITES) for h in hosts):
        return True
    return was and any(b.startswith(BROWSERS) for b in mics)


_call = {"at": 0, "on": False}


def in_call(now):
    if abs(now - _call["at"]) > 10000:  # every surface asks; one look in 10 seconds is enough
        _call["on"] = call_now(_call["on"], front_hosts(now), mic_apps(), zoom_meeting())
        _call["at"] = now
    return _call["on"]



# ---------- picking ----------

def meaning(card):
    m = card.get("meaning") or {}
    if isinstance(m, str):
        return m.strip(), ""
    return str(m.get("ja") or "").strip(), str(m.get("en") or "").strip()


def _fsrs_due(card, now):
    f = card.get("fsrs") or {}
    state = f.get("state") or ("new" if not f.get("reps") else "review")
    return state != "new" and (f.get("due") or 0) <= now, f.get("due") or 0


def candidates(cards, langs=None):
    out, seen = [], set()
    for c in cards:
        if c.get("deleted") or c.get("status", "active") != "active":
            continue
        term = " ".join(str(c.get("term") or "").split())
        ja, en = meaning(c)
        lang = str(c.get("lang") or "")
        if not term or not (ja or en) or (langs and lang not in langs):
            continue
        key = (lang, term.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def pick(cards, words, n=3, langs=None, now=None, rnd=None, lang_at=None):
    """The next round: up to n cards, in different languages where possible.
    lang_at = {lang: ms last shown}: languages shown longest ago go first, so every language gets its turn."""
    now = now or now_ms()
    rnd = rnd or random.Random(now // 60000)
    back, due, rest = [], [], []
    for c in candidates(cards, langs):
        w = words.get(c["id"]) or {}
        if w.get("state") in LEARNED:  # learned words drop out for good
            continue
        if w.get("state") == "learning" and (w.get("due") or 0) <= now:
            back.append((w.get("due") or 0, c))
            continue
        if now - (w.get("lastShown") or 0) < COOLDOWN * 1000:
            continue
        if w.get("state") == "learning":  # waiting for its next step
            continue
        is_due, when = _fsrs_due(c, now)
        if is_due:
            due.append((when, c))
        else:
            rest.append((w.get("lastShown") or 0, rnd.random(), c))
    order = [c for _, c in sorted(back, key=lambda x: x[0])] + [c for _, c in sorted(due, key=lambda x: x[0])] \
        + [c for *_, c in sorted(rest, key=lambda x: (x[0], x[1]))]
    chosen = [c for c in order[:len(back)]][:n]  # OK words whose time has come always go first
    lang_at = lang_at or {}
    queues = {}
    for c in order[len(back):]:  # each language's cards, best first
        queues.setdefault(c.get("lang") or "", []).append(c)
    turn = sorted(queues, key=lambda lg: (lang_at.get(lg) or 0, rnd.random()))
    while len(chosen) < n and any(queues.values()):  # deal round and round, the language shown longest ago first
        for lg in turn:
            if len(chosen) >= n:
                break
            if queues[lg]:
                chosen.append(queues[lg].pop(0))
    return chosen


# ---------- IPA and Japanese for every word ----------

EO = {"a": "a", "b": "b", "c": "ts", "ĉ": "tʃ", "d": "d", "e": "e", "f": "f", "g": "ɡ", "ĝ": "dʒ", "h": "h", "ĥ": "x",
      "i": "i", "j": "j", "ĵ": "ʒ", "k": "k", "l": "l", "m": "m", "n": "n", "o": "o", "p": "p", "r": "r", "s": "s",
      "ŝ": "ʃ", "t": "t", "u": "u", "ŭ": "w", "v": "v", "z": "z"}
TOK = set("aeijklmnopstuw")
VOWELS = set("aeiou")


def _syllabify(word, stress_at):
    """Put ˈ before the consonant that opens the stressed vowel's syllable. stress_at = index of that vowel."""
    i = stress_at
    if i > 0 and word[i - 1] not in VOWELS:
        i -= 1
        if word[i] in "lr" and i > 0 and word[i - 1] not in VOWELS and word[i - 1] not in "lrmnjŭ":
            i -= 1  # pr, kl, tr ... open the syllable together
    return word[:i] + "ˈ" + word[i:]


def ipa_for(term, lang):
    """IPA from spelling for the languages written the way they sound. '' when the rules do not apply."""
    words = re.findall(r"[^\s,.;:!?()\[\]\"'“”«»/–—-]+", unicodedata.normalize("NFC", str(term or "")).lower())
    if not words or lang not in ("eo", "tok"):
        return ""
    out = []
    for wd in words:
        if lang == "eo":
            if any(ch not in EO for ch in wd):
                return ""
            vow = [k for k, ch in enumerate(wd) if ch in VOWELS]
            if len(vow) > 1:
                wd = _syllabify(wd, vow[-2])  # Esperanto: the stress is on the last vowel but one
            out.append("".join(EO.get(ch, ch) for ch in wd))
        else:
            if any(ch not in TOK for ch in wd):
                return ""
            vow = [k for k, ch in enumerate(wd) if ch in VOWELS]
            out.append(("ˈ" + wd) if len(vow) > 1 else wd)  # Toki Pona: the first syllable
    return " ".join(out)


def _fill():
    return _read("fill.json", {})


POS = ("noun", "verb", "adjective", "adverb", "pronoun", "preposition", "conjunction", "interjection", "numeral",
       "particle", "article", "affix", "phrase", "sentence")


def wants_fill(card, fill):
    """Every word needs a fill entry with a definition (it also brings IPA, Japanese and the part of speech)."""
    f = fill.get(card["id"]) or {}
    return not f.get("def") or "other" not in f


FILL_BATCH = 50
FILL_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items"], "properties": {"items": {
    "type": "array", "items": {"type": "object", "additionalProperties": False,
                               "required": ["id", "ipa", "ja", "def", "pos", "other"],
                               "properties": {"id": {"type": "string"}, "ipa": {"type": "string"}, "ja": {"type": "string"},
                                              "def": {"type": "string"}, "pos": {"type": "string", "enum": list(POS)},
                                              "other": {"type": "object", "additionalProperties": False,
                                                        "required": ["pos", "def", "ja"],
                                                        "properties": {"pos": {"type": "string", "enum": list(POS) + [""]},
                                                                       "def": {"type": "string"}, "ja": {"type": "string"}}}}}}}}
FILL_SYSTEM = ("You help a Japanese learner of languages. For each word give its IPA (broad, with the stress mark ˈ, "
               "no slashes; the usual pronunciation of that language, American for English) and a short natural Japanese "
               "meaning (a few words, like a dictionary), its part of speech, and a short definition IN ENGLISH the way a "
               "learner's English-English dictionary explains it (one sentence, simple words, no translation, never "
               "repeating the word itself; for a phrase or greeting, say when it is used). Keep the id. If the word "
               "already has a Japanese meaning, repeat it. In `other`, give ONE other common meaning only when it is "
               "clearly different from the first (another part of speech with another sense, or an unrelated sense, like "
               "English 'company': a business / being with someone) - with its part of speech, a one-sentence English "
               "definition and a short Japanese meaning. Not a synonym, not a small nuance. When there is none, leave "
               "all three fields empty.")


def ask_fill(items, opener=None, timeout=90):
    """[{id, term, lang, en, ja}] -> {id: {ipa, ja}} from Claude (Haiku). Raises OSError when it cannot be had now."""
    import cards as cards_mod  # the Desk's key and the Max route (claude_max is installed there)
    key = cards_mod.lifelog.api_key()
    if not key:
        raise OSError("no key")
    text = "\n".join(json.dumps(x, ensure_ascii=False) for x in items)
    body = {"model": cards_mod.MODEL, "max_tokens": 6000, "system": FILL_SYSTEM,
            "output_config": {"format": {"type": "json_schema", "schema": FILL_SCHEMA}},
            "messages": [{"role": "user", "content": text}]}
    req = urllib.request.Request(cards_mod.API, data=json.dumps(body).encode(), headers={
        "x-api-key": key, "anthropic-version": cards_mod.API_VERSION, "content-type": "application/json",
        "user-agent": "tatsuki-desk"})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            res = json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise OSError(str(e)) from None
    out = next((b.get("text") for b in res.get("content", []) if b.get("type") == "text"), "")
    try:
        got = json.loads(out).get("items") or []
    except (TypeError, ValueError, AttributeError):
        raise OSError("unreadable answer") from None
    wanted = {x["id"] for x in items}
    return {str(g.get("id")): {"ipa": " ".join(str(g.get("ipa") or "").strip("/[] ").split())[:120],
                               "ja": " ".join(str(g.get("ja") or "").split())[:120],
                               "def": " ".join(str(g.get("def") or "").split())[:240],
                               "pos": g.get("pos") if g.get("pos") in POS else "",
                               "other": _other(g.get("other"))}
            for g in got if isinstance(g, dict) and g.get("id") in wanted}


def _other(o):
    """The second meaning from Claude, cleaned; {} when there is none."""
    if not isinstance(o, dict):
        return {}
    d, ja = " ".join(str(o.get("def") or "").split())[:240], " ".join(str(o.get("ja") or "").split())[:120]
    if not d or not ja:
        return {}
    return {"pos": o.get("pos") if o.get("pos") in POS else "", "def": d, "ja": ja}


def fill_pass(cards, ask=None, limit=FILL_BATCH):
    """Fill IPA / Japanese for up to `limit` words that lack them. Returns how many were filled."""
    fill = _fill()
    todo = [c for c in candidates(cards) if wants_fill(c, fill)][:limit]
    if not todo:
        return 0
    items = []
    for c in todo:
        ja, en = meaning(c)
        items.append({"id": c["id"], "term": " ".join(str(c.get("term") or "").split()), "lang": c.get("lang") or "",
                      "en": en, "ja": ja})
    got = (ask or ask_fill)(items)
    with _lock:
        fill = _fill()
        for c in todo:
            g = got.get(c["id"])
            if g:
                old = fill.get(c["id"]) or {}
                fill[c["id"]] = {k: g.get(k) or old.get(k) or "" for k in ("ipa", "ja", "def", "pos")}
                fill[c["id"]]["other"] = g.get("other") or {}
        _write("fill.json", fill)
    return len(got)


def fill_watch(load_cards, every=600):
    """Server thread (4747): fill a batch every 10 minutes while some words still lack IPA or Japanese."""
    time.sleep(90)
    while True:
        try:
            cs = load_cards()
            fill = _fill()
            if any(wants_fill(c, fill) for c in candidates(cs)):
                fill_pass(cs)
        except Exception as e:  # never stop the loop
            print("floatcards fill:", type(e).__name__, e, file=sys.stderr, flush=True)
        time.sleep(every)


TIP = ("発音", "Pronunciation")  # lesson cards keep a pronunciation tip where a meaning would be


def public(card, w=None, fill=None):
    ja, en = meaning(card)
    tip = ""
    if ja.startswith(TIP):
        tip, ja = ja, ""
    w = w or {}
    f = (fill or {}).get(card["id"]) or {}
    ja = ja or f.get("ja") or ""
    ipa = str(card.get("ipa") or "").strip() or ipa_for(card.get("term"), card.get("lang")) or f.get("ipa") or ""
    return {"id": card["id"], "term": " ".join(str(card.get("term") or "").split()), "lang": card.get("lang") or "",
            "ipa": ipa.strip("/ "), "meaning": ja or en, "meaningEn": en if ja else "",
            "def": f.get("def") or en or "", "tip": tip[:200], "pos": str(card.get("pos") or "").strip().lower()[:20] or f.get("pos") or "",
            "other": f.get("other") or {}, "voice": card.get("lang") in VOICE or card.get("lang") in OMNI,
            "learning": w.get("state") == "learning", "step": w.get("step", -1)}


# ---------- the voice ----------
# The Mac's best voice for the locale (English is American, Portuguese is Brazilian, Arabic is Modern Standard,
# Chinese is Mainland Mandarin). Languages the Mac cannot speak go to OmniVoice on this Mac (desk/eo_tts.py).
VOICE = {"en": "en_US", "ru": "ru_", "de": "de_DE", "es": "es_ES", "fr": "fr_FR", "pt": "pt_BR", "id": "id_ID",
         "vi": "vi_VN", "zh": "zh_CN", "cmn": "zh_CN", "hi": "hi_IN", "ar": "ar_"}
OMNI = {"eo", "sr", "sw", "ky", "tg"}


def speak_card(cards, card_id):
    """GET /api/floatcards/speak?id=<card id>: only words that are on his cards are read (no free text from a page)."""
    c = next((c for c in candidates(cards) if c["id"] == card_id), None)
    if not c:
        return 404, {"error": "not found"}
    return speak(c.get("term"), c.get("lang"))


def speak(text, lang):
    """-> (200, m4a) from the Mac's best voice (en: an American one). Made once per word and kept in voice/."""
    text = " ".join(str(text or "").split())[:80]
    if (lang not in VOICE and lang not in OMNI) or not text:
        return 400, {"error": "bad request"}
    import hashlib
    path = _path(os.path.join("voice", hashlib.sha1(f"{lang}:{text}".encode()).hexdigest()[:20] + ".m4a"))
    if os.path.exists(path):
        with open(path, "rb") as f:
            return 200, f.read()
    if lang in OMNI:
        import eo_tts
        try:
            code, body = 200, eo_tts.speak(text, "female", "eo" if lang == "eo" else lang, 0.9)
        except eo_tts.Unavailable:
            return 503, {"error": "no voice"}
    else:
        import reader
        vs = [v for v in reader.voices() if v["lang"].startswith(VOICE[lang]) and not reader.NOVELTY.match(v["name"])]
        if not vs:  # never read a word with another language's voice
            return 503, {"error": "no voice"}
        vs.sort(key=lambda v: reader.voice_rank(v["name"]))
        code, body = reader.speak({"text": text, "lang": lang, "rate": 0.9, "voice": vs[0]["name"]})
    if code == 200 and len(body) < 2000:  # an empty sound (no voice could speak): never keep it
        return 500, {"error": "no sound"}
    if code == 200:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(body)
    return code, body


# ---------- the round ----------

def next_round(cards, surface="desk", now=None, force=False, quiet=None):
    """GET /api/floatcards/next. Claims the round for `surface` when it is due; otherwise returns no cards."""
    now = now or now_ms()
    surface = surface if surface in SURFACES else "desk"
    s = settings()
    if not s["on"] and not force:
        return {"cards": [], "why": "off"}
    if not force:
        why = quiet(now) if quiet else quiet_reason(now)
        if why:
            return {"cards": [], "why": why}
    with _lock:
        st = _read("state.json", {})
        wait = (st.get("lastAt") or 0) + s["every"] * 60000 - now
        if wait > SLACK * 1000 and not force:
            return {"cards": [], "why": "wait", "wait": wait // 1000}
        words = _read("words.json", {})
        lang_at = st.get("langAt") if isinstance(st.get("langAt"), dict) else {}
        chosen = pick(cards, words, s["count"] * s["groups"], s["langs"], now, lang_at=lang_at)
        for c in chosen:
            lang_at[c.get("lang") or ""] = now
        rounds = (st.get("rounds") or 0) + (1 if chosen else 0)
        st.update({"lastAt": now, "surface": surface, "batch": [c["id"] for c in chosen], "langAt": lang_at,
                   "rounds": rounds})
        _write("state.json", st)
        if not chosen:
            return {"cards": [], "why": "none"}
        for c in chosen:
            w = words.setdefault(c["id"], {})
            w["lastShown"], w["shows"] = now, (w.get("shows") or 0) + 1
            _log(c["id"], "show", surface, now)
        _write("words.json", words)
    fill = _fill()
    out = {"cards": [public(c, words.get(c["id"]), fill) for c in chosen], "seconds": s["seconds"], "every": s["every"],
           "per": s["count"]}
    if rounds % CHEER_EVERY == 0:
        out["cheer"] = cheer(now)
    return out


# ---------- the phone (the Secretary web app) ----------
# The phone cannot ask this Mac, so the Mac hands it the next words ahead of time (inside the Secretary's snapshot) and the
# phone runs its own clock while the app is open. What it showed and what he pressed comes back later, in one go.

PHONE_POOL = 40


def phone_pool(cards, n=PHONE_POOL, now=None):
    """The next n words, best first, in the same order the Desk would show them. Nothing is marked as shown here."""
    now = now or now_ms()
    s = settings()
    if not s["on"]:
        return {"on": False, "every": s["every"], "cards": []}
    with _lock:
        words = _read("words.json", {})
        st = _read("state.json", {})
    lang_at = dict(st.get("langAt")) if isinstance(st.get("langAt"), dict) else {}
    fill = _fill()
    return {"on": True, "every": s["every"],
            "cards": [public(c, words.get(c["id"]), fill) for c in pick(cards, words, n, s["langs"], now, lang_at=lang_at)]}


def phone_acts(acts, now=None):
    """What the phone showed and what he pressed there: [{c: card id, a: show|ok|known|new|seen|mostly|know, at: ms}]. Returns how many counted."""
    now = now or now_ms()
    done = 0
    for a in (acts if isinstance(acts, list) else [])[:200]:
        if not isinstance(a, dict):
            continue
        cid, what = str(a.get("c") or ""), a.get("a")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid) or what not in ("show", "ok", "known", "new", "seen", "mostly", "know"):
            continue
        try:
            at = int(a.get("at"))
        except (TypeError, ValueError):
            at = now
        at = at if now - 3 * 86400000 <= at <= now else now
        if what == "show":
            with _lock:
                words = _read("words.json", {})
                w = words.setdefault(cid, {})
                w["lastShown"], w["shows"] = max(at, w.get("lastShown") or 0), (w.get("shows") or 0) + 1
                _write("words.json", words)
                _log(cid, "show", "phone", at)
        else:
            act(cid, what, "phone", at)
        done += 1
    return done


def tally(now=None):
    """Distinct words met today and this month, OKs today (this Mac's date), from log.jsonl."""
    dt = datetime.fromtimestamp((now or now_ms()) / 1000)
    day, month = dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m")
    seen_day, seen_month, ok_day, langs = set(), set(), set(), set()
    try:
        with open(_path("log.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                d = datetime.fromtimestamp(e.get("at", 0) / 1000).strftime("%Y-%m-%d")
                if not d.startswith(month):
                    continue
                if e.get("act") == "show":
                    seen_month.add(e.get("card"))
                    if d == day:
                        seen_day.add(e.get("card"))
                elif e.get("act") in ("ok", "new", "seen", "mostly") and d == day:
                    ok_day.add(e.get("card"))
    except OSError:
        pass
    return {"today": len(seen_day), "month": len(seen_month), "ok": len(ok_day)}


PRAISE = ("Nice work.", "Keep it rolling.", "Your brain is soaking it up.", "Small steps add up.",
          "That's how languages stick.", "Good stuff.")


def learned_count():
    return sum(1 for w in _read("words.json", {}).values() if w.get("state") in LEARNED)


def cheer(now=None):
    t = tally(now)
    return {**t, "learned": learned_count(), "text": random.choice(PRAISE)}


def quiet_reason(now):
    if is_night(datetime.fromtimestamp(now / 1000)):
        return "night"
    if in_call(now):
        return "call"
    return ""


def next_step(w, what):
    """The step a word goes to after an answer (None = never again / back to the usual order is decided by the caller)."""
    prev = w.get("step", -1) if w.get("state") == "learning" else None
    if what == "ok":  # the old OK (the phone still sends it): one step up
        return 0 if prev is None else prev + 1
    base = GRADE_BASE[what]
    if prev is None:
        return base
    if what == "new":
        return 0
    if what == "seen":
        return min(prev + 1, base)
    return max(prev + 1, base)  # mostly


def act(card_id, what, surface="", now=None):
    """POST /api/floatcards/<id>/new|seen|mostly|know (and the old ok|known|skip)."""
    now = now or now_ms()
    what = "known" if what == "know" else what
    if what not in ("ok", "known", "skip", "new", "seen", "mostly") or not card_id or len(card_id) > 80:
        return 400, {"error": "bad request"}
    with _lock:
        words = _read("words.json", {})
        w = words.setdefault(card_id, {})
        if what in ("ok", "new", "seen", "mostly"):
            step = next_step(w, what)
            if step >= len(STEPS):
                w.update({"state": "done", "step": step, "due": 0, "learnedAt": now})
            else:
                w.update({"state": "learning", "step": step, "due": now + STEPS[step] * 1000})
            w["grade"] = what if what != "ok" else "new"
        elif what == "known":
            w.update({"state": "known", "due": 0, "grade": "know", "learnedAt": now})
        w["at"] = now
        _write("words.json", words)
        _log(card_id, what, surface if surface in SURFACES else "", now)
    return 200, {"id": card_id, **w}


def today(now=None):
    """How many words showed, got OK and Got it today (this Mac's date)."""
    day = datetime.fromtimestamp((now or now_ms()) / 1000).strftime("%Y-%m-%d")
    out = {"show": 0, "ok": 0, "known": 0}
    try:
        with open(_path("log.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                a = "ok" if e.get("act") in ("new", "seen", "mostly") else e.get("act")
                if datetime.fromtimestamp(e.get("at", 0) / 1000).strftime("%Y-%m-%d") == day and a in out:
                    out[a] += 1
    except OSError:
        pass
    return out


def view(cards, now=None):
    """GET /api/floatcards: settings, today's counts, the languages there are and how many words wait."""
    now = now or now_ms()
    words = _read("words.json", {})
    pool = candidates(cards)
    langs = {}
    for c in pool:
        langs[c.get("lang") or ""] = langs.get(c.get("lang") or "", 0) + 1
    st = _read("state.json", {})
    return {"settings": settings(), "today": today(now), "langs": langs, "words": len(pool),
            "learning": sum(1 for w in words.values() if w.get("state") == "learning"),
            "known": sum(1 for w in words.values() if w.get("state") in LEARNED),
            "lastAt": st.get("lastAt") or 0, "surface": st.get("surface") or "", "quiet": quiet_reason(now)}


if __name__ == "__main__":
    if sys.argv[1:2] == ["status"]:
        try:
            with open(os.path.join(DATA, "cards.json"), encoding="utf-8") as f:
                all_cards = json.load(f)
        except (OSError, ValueError):
            all_cards = []
        v = view(all_cards)
        v["next"] = [public(c, None, _fill()) for c in pick(all_cards, _read("words.json", {}), v["settings"]["count"] * v["settings"]["groups"], v["settings"]["langs"])]
        print(json.dumps(v, ensure_ascii=False, indent=1))
    else:
        print(__doc__)
