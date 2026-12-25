#!/usr/bin/env python3
"""Tatsuki's Desk — Floating words: a few words to learn drift up in a corner of the screen, then fade by themselves.

Every few minutes (2 by default) one surface — the Desk page, the Transcribe page or Chrome (the Site Timer
extension) — asks GET /api/floatcards/next. The server keeps ONE clock for all of them: the first surface that asks
once the gap has passed gets the words (3 by default) and the others get nothing, so the same words never show in
three places. A surface only asks while it is in front and visible.

- Words come from the Desk's `cards` (Reader, Translate, lessons; the place before Anki). Nothing is copied:
  this module keeps only its own small notes per card id in desk/data/floatcards/words.json.
- Order: words he pressed OK on whose time has come -> cards whose FSRS review is due -> the rest, least
  recently shown first. A card needs a meaning. The words of one round are in different languages when possible,
  and the languages take turns (least recently shown first), so a big deck (Esperanto) does not crowd out the rest.
- Every 3rd round (CHEER_EVERY) also carries a short note of praise: words met today and this month, OKs today.
- OK = "I want to learn this": it comes back after 10 min, 1 h, 4 h, 1 day, 3 days, 7 days, then goes back to
  the ordinary order. Got it = never float again. Doing nothing = it fades; the same word waits 6 hours.
- The cards' own FSRS state and Anki are never changed (Anki is where the real reviews happen).
- Quiet: from bedtime (21:30 by default, desk/bedtime.py) until 4:30 on this Mac's clock, and while Transcribe is
  recording. The pages themselves stay quiet during Study Focus full screen, an open dialog or the AI mini window.
- No AI and nothing sent anywhere.

  python3 desk/floatcards.py status    settings, today's counts, what the next round would be (changes nothing)
"""
import json
import os
import random
import sys
import threading
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DESK_DATA_DIR") or os.path.join(ROOT, "data")
DIR = os.environ.get("FLOATCARDS_DIR") or os.path.join(DATA, "floatcards")

DEFAULTS = {"on": True, "every": 2, "count": 3, "seconds": 15, "langs": []}
EVERY = (1, 2, 3, 5, 10, 15, 30, 60, 120)  # minutes between rounds
SECONDS = (8, 10, 15, 20, 30, 45, 60)  # how long a round stays on screen
STEPS = (10 * 60, 3600, 4 * 3600, 86400, 3 * 86400, 7 * 86400)  # OK: when the word comes back, in seconds
COOLDOWN = 6 * 3600  # a word shown and left alone waits this long
SLACK = 5  # a surface that asks a few seconds early still gets the round
UNTIL = 4 * 60 + 30  # the night ends at 4:30 (the same as bedtime.py)
RECORDING = 30  # audio written this recently means Transcribe is recording
SURFACES = ("desk", "transcribe", "chrome")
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
    for key, allowed in (("every", EVERY), ("seconds", SECONDS), ("count", (1, 2, 3, 4, 5))):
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


def recording(now=None):
    """True while a Transcribe recording is still writing audio."""
    base = os.path.join(os.environ.get("TRANSCRIBE_DIR") or os.path.join(DATA, "transcribe"), "sessions")
    now = (now or now_ms()) / 1000
    try:
        names = os.listdir(base)
    except OSError:
        return False
    for sid in names:
        for f in ("audio.pcm", "them.pcm"):
            try:
                if now - os.path.getmtime(os.path.join(base, sid, f)) < RECORDING:
                    return True
            except OSError:
                pass
    return False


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
        if w.get("state") == "known":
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
    chosen, used = [], set()
    for c in order[:len(back)]:  # OK words whose time has come always go first
        if len(chosen) < n and c.get("lang") not in used:
            chosen.append(c)
            used.add(c.get("lang"))
    lang_at = lang_at or {}
    firsts = {}
    for c in order:  # the best card of each language
        firsts.setdefault(c.get("lang") or "", c)
    turn = sorted(firsts, key=lambda lg: (lang_at.get(lg) or 0, rnd.random()))
    for lg in turn:  # one per language, the language shown longest ago first
        if len(chosen) >= n:
            break
        if lg not in used:
            chosen.append(firsts[lg])
            used.add(lg)
    for c in order:
        if len(chosen) >= n:
            break
        if c not in chosen:
            chosen.append(c)
    return chosen


def public(card, w=None):
    ja, en = meaning(card)
    w = w or {}
    return {"id": card["id"], "term": " ".join(str(card.get("term") or "").split()), "lang": card.get("lang") or "",
            "ipa": str(card.get("ipa") or "").strip(), "meaning": ja or en, "meaningEn": en if ja else "",
            "learning": w.get("state") == "learning", "step": w.get("step", -1)}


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
        chosen = pick(cards, words, s["count"], s["langs"], now, lang_at=lang_at)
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
    out = {"cards": [public(c, words.get(c["id"])) for c in chosen], "seconds": s["seconds"], "every": s["every"]}
    if rounds % CHEER_EVERY == 0:
        out["cheer"] = cheer(now)
    return out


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
                elif e.get("act") == "ok" and d == day:
                    ok_day.add(e.get("card"))
    except OSError:
        pass
    return {"today": len(seen_day), "month": len(seen_month), "ok": len(ok_day)}


PRAISE = ("Nice work.", "Keep it rolling.", "Your brain is soaking it up.", "Small steps add up.",
          "That's how languages stick.", "Good stuff.")


def cheer(now=None):
    t = tally(now)
    return {**t, "text": random.choice(PRAISE)}


def quiet_reason(now):
    if is_night(datetime.fromtimestamp(now / 1000)):
        return "night"
    if recording(now):
        return "recording"
    return ""


def act(card_id, what, surface="", now=None):
    """POST /api/floatcards/<id>/ok|known|skip."""
    now = now or now_ms()
    if what not in ("ok", "known", "skip") or not card_id or len(card_id) > 80:
        return 400, {"error": "bad request"}
    with _lock:
        words = _read("words.json", {})
        w = words.setdefault(card_id, {})
        if what == "ok":
            step = (w.get("step", -1) + 1) if w.get("state") == "learning" else 0
            if step >= len(STEPS):
                w.update({"state": "done", "step": step, "due": 0})
            else:
                w.update({"state": "learning", "step": step, "due": now + STEPS[step] * 1000})
        elif what == "known":
            w.update({"state": "known", "due": 0})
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
                if datetime.fromtimestamp(e.get("at", 0) / 1000).strftime("%Y-%m-%d") == day and e.get("act") in out:
                    out[e["act"]] += 1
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
            "known": sum(1 for w in words.values() if w.get("state") == "known"),
            "lastAt": st.get("lastAt") or 0, "surface": st.get("surface") or "", "quiet": quiet_reason(now)}


if __name__ == "__main__":
    if sys.argv[1:2] == ["status"]:
        try:
            with open(os.path.join(DATA, "cards.json"), encoding="utf-8") as f:
                all_cards = json.load(f)
        except (OSError, ValueError):
            all_cards = []
        v = view(all_cards)
        v["next"] = [public(c) for c in pick(all_cards, _read("words.json", {}), v["settings"]["count"], v["settings"]["langs"])]
        print(json.dumps(v, ensure_ascii=False, indent=1))
    else:
        print(__doc__)
