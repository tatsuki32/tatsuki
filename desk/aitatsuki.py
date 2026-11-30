"""AI Tatsuki, step 1: Tatsuki's own voice.

Finds short clips where only Tatsuki speaks in the Transcribe recordings (meeting mode keeps his microphone on its own track;
in-person recordings are skipped because other people share that microphone), lets him listen and pick one per language,
and then speaks any sentence in a voice like his with OmniVoice (desk/omnivoice/speak_server.py, voice "me:<lang>").
Everything stays on this Mac: the clips, the reference voice and the sentences. Standard library only (Python 3.9).

Data: desk/data/aitatsuki/ (kept out of the GitHub backups)
  candidates.json   the clips found, with whisper's words and language
  voice/<lang>.wav  the picked reference voice (16 kHz mono), voice/<lang>.json its words and where it came from
  say/<hash>.m4a    sentences already made

  python3 desk/aitatsuki.py scan|status|say "<text>" [lang]
Requirements: https://claude.ai/artifact/Hqt8CKCZTkGDNfWaLhskKp
"""
import array
import audioop
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("AITATSUKI_DIR") or os.path.join(ROOT, "data", "aitatsuki")
SESSIONS = os.environ.get("AITATSUKI_SESSIONS") or os.path.join(ROOT, "data", "transcribe", "sessions")
VOICE_DIR = os.path.join(DATA, "voice")
SAY_DIR = os.path.join(DATA, "say")
ENGINE = os.path.join(ROOT, "transcribe", "engine")
WHISPER = os.path.join(ENGINE, "whisper-cli")
WMODEL = os.path.join(ENGINE, "models", "ggml-large-v3-turbo.bin")

RATE = 16000
FRAME = RATE // 10          # 100 ms
CLIP = 8                    # seconds per candidate: a longer reference makes every sentence slower (15 s -> 14 s a sentence, 7 s -> 7 s)
MAX_PER_SESSION = 2
MAX_CANDIDATES = 10
LANGS = ("ja", "en")
GREETING = {"en": "Hi, I'm AI Tatsuki.", "ja": "こんにちは、AI タツキです。"}
ID_RE = re.compile(r"^[0-9a-f]{32}$")

_lock = threading.Lock()
_scan = {"running": False, "error": None, "at": None}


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


# ---------- finding clips ----------

def _levels(path):
    """RMS and peak per 100 ms frame of a 16 kHz 16-bit mono PCM file."""
    rms, peak = array.array("H"), array.array("H")
    with open(path, "rb") as f:
        while True:
            b = f.read(FRAME * 2)
            if len(b) < FRAME * 2:
                break
            rms.append(min(65535, audioop.rms(b, 2)))
            peak.append(min(65535, audioop.max(b, 2)))
    return rms, peak


def _floor(levels):
    s = sorted(levels)
    return s[len(s) // 5] if s else 0


def windows(rms, peak, other=None, clip=CLIP):
    """Best clip-long windows where the mic is voiced most of the time, nothing clips and (meetings) the other side is quiet.
    Returns [(score, start_frame)], best first, not overlapping."""
    n = clip * 10
    if len(rms) < n:
        return []
    th = max(250, _floor(rms) * 3)
    voiced = [1 if x >= th else 0 for x in rms]
    hot = [1 if x >= 32000 else 0 for x in peak]
    loud_other = None
    if other is not None:
        oth = max(250, _floor(other) * 3)
        loud_other = [1 if (i < len(other) and other[i] >= oth) else 0 for i in range(len(rms))]
    out = []
    i = 0
    while i + n <= len(rms):
        v = sum(voiced[i:i + n]) / n
        if v >= 0.6 and sum(hot[i:i + n]) == 0 and (loud_other is None or sum(loud_other[i:i + n]) / n <= 0.05):
            out.append((round(v, 3), i))
        i += 10  # 1 s steps
    out.sort(key=lambda t: -t[0])
    picked = []
    for score, start in out:
        if all(abs(start - s) >= n for _, s in picked):
            picked.append((score, start))
        if len(picked) >= MAX_PER_SESSION:
            break
    return picked


def _sources():
    """(session id, title, mic pcm, other-side pcm or None) for recordings where the mic holds only Tatsuki."""
    out = []
    try:
        names = sorted(os.listdir(SESSIONS))
    except OSError:
        return out
    for sid in names:
        if not ID_RE.match(sid):
            continue
        d = os.path.join(SESSIONS, sid)
        meta = _read_json(os.path.join(d, "meta.json"), {})
        mode = meta.get("mode") or "mic"
        mic = os.path.join(d, "audio.pcm")
        if meta.get("source") != "recording" or meta.get("status") != "done" or mode not in ("mic", "meeting") or not os.path.exists(mic):
            continue
        them = os.path.join(d, "them.pcm") if mode == "meeting" else None
        out.append((sid, str(meta.get("title") or "")[:80], mic, them if them and os.path.exists(them) else None, meta.get("created") or 0))
    return out


def _cut(pcm, start_s, dur_s):
    with open(pcm, "rb") as f:
        f.seek(int(start_s * RATE) * 2)
        return f.read(int(dur_s * RATE) * 2)


def _wav(raw):
    import io
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(raw)
    return buf.getvalue()


def _whisper(wav_bytes):
    """(words, language) for a short clip, with the Transcribe engine. Empty when it is not installed."""
    if not (os.path.exists(WHISPER) and os.path.exists(WMODEL)):
        return "", ""
    with tempfile.TemporaryDirectory() as d:
        src, stem = os.path.join(d, "c.wav"), os.path.join(d, "c")
        with open(src, "wb") as f:
            f.write(wav_bytes)
        cmd = [WHISPER, "-m", WMODEL, "-f", src, "-l", "auto", "-t", "4", "-oj", "-of", stem, "-np"]
        r = subprocess.run(cmd, capture_output=True, timeout=300)
        if r.returncode != 0:  # the GPU may be busy or unavailable: the CPU is slower but works
            r = subprocess.run(cmd + ["-ng"], capture_output=True, timeout=600)
        res = _read_json(stem + ".json", {}) if r.returncode == 0 else {}
    text = " ".join(" ".join(str(s.get("text") or "").split()) for s in res.get("transcription") or []).strip()
    return text, str((res.get("result") or {}).get("language") or "")


def scan(transcribe=True):
    """Look through the recordings again and keep the best clips."""
    found = []
    for sid, title, mic, them, created in _sources():
        rms, peak = _levels(mic)
        other = _levels(them)[0] if them else None
        for score, start in windows(rms, peak, other):
            found.append({"id": f"{sid}-{start // 10}", "sid": sid, "title": title, "start": start // 10, "dur": CLIP,
                          "score": score, "created": created})
    found.sort(key=lambda c: (-c["score"], -c["created"]))
    old = {c["id"]: c for c in _read_json(os.path.join(DATA, "candidates.json"), {}).get("items", [])}
    kept = []
    for c in found[:MAX_CANDIDATES * 2]:
        prev = old.get(c["id"])
        if prev and "text" in prev:
            c["text"], c["lang"] = prev["text"], prev.get("lang", "")
        elif transcribe:
            c["text"], c["lang"] = _whisper(clip_wav(c))
        if transcribe and len((c.get("text") or "").replace(" ", "")) < 12:
            continue  # loud but hardly any words: music, noise, laughter
        kept.append(c)
        if len(kept) >= MAX_CANDIDATES:
            break
    found = kept
    _write_json(os.path.join(DATA, "candidates.json"), {"at": time.time(), "items": found})
    return found


def start_scan():
    with _lock:
        if _scan["running"]:
            return
        _scan.update(running=True, error=None)

    def run():
        try:
            scan()
        except Exception as e:  # noqa: BLE001 -- shown on the page
            _scan["error"] = str(e)[:200]
        finally:
            _scan.update(running=False, at=time.time())
    threading.Thread(target=run, daemon=True).start()


def candidates():
    return _read_json(os.path.join(DATA, "candidates.json"), {}).get("items", [])


def _find(cid):
    return next((c for c in candidates() if c.get("id") == cid), None)


def clip_wav(c):
    pcm = os.path.join(SESSIONS, c["sid"], "audio.pcm")
    return _wav(_cut(pcm, c["start"], c["dur"]))


def clip(cid):
    c = _find(str(cid or ""))
    if not c or not ID_RE.match(c.get("sid", "")):
        return 404, {"error": "not found"}
    return 200, clip_wav(c)


# ---------- the picked voice ----------

def voices():
    out = {}
    for lang in LANGS:
        info = _read_json(os.path.join(VOICE_DIR, lang + ".json"), None)
        if info and os.path.exists(os.path.join(VOICE_DIR, lang + ".wav")):
            out[lang] = {"from": info.get("from"), "at": info.get("at"), "text": info.get("text", "")}
    return out


def use(cid, lang=None):
    """Make a candidate the reference voice for its language (or the one asked for)."""
    c = _find(str(cid or ""))
    if not c:
        return 404, {"error": "not found"}
    lang = lang if lang in LANGS else (c.get("lang") if c.get("lang") in LANGS else "ja")
    data = clip_wav(c)
    os.makedirs(VOICE_DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(VOICE_DIR, lang + ".wav"), "wb") as f:
        f.write(data)
    text = c.get("text")
    if text is None:
        text = _whisper(data)[0]
    _write_json(os.path.join(VOICE_DIR, lang + ".json"), {"text": text, "from": c["id"], "at": time.time()})
    return 200, view()


# ---------- speaking ----------

def _omni():
    sys.path.insert(0, ROOT)
    import eo_tts
    return eo_tts


def say(text, lang="en"):
    """One sentence in Tatsuki's voice -> m4a bytes. Made once, then kept."""
    text = " ".join(str(text or "").split())[:600]
    lang = lang if lang in LANGS else "en"
    if not text:
        return 400, {"error": "No text"}
    v = voices()
    vlang = lang if lang in v else next(iter(v), None)  # one picked clip can speak the other language too
    if not vlang:
        return 409, {"error": "Pick your voice first"}
    stamp = int(os.path.getmtime(os.path.join(VOICE_DIR, vlang + ".wav")))
    h = hashlib.sha256(f"{vlang}|{lang}|{stamp}|{text}".encode()).hexdigest()
    path = os.path.join(SAY_DIR, h[:2], h + ".m4a")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return 200, f.read()
    eo = _omni()
    try:
        eo.ensure_server()
        _check_clone(eo)
        req = urllib.request.Request(eo.URL + "/speak", data=json.dumps({"text": text, "voice": "me:" + vlang, "lang": lang}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            wav = r.read()
    except (eo.Unavailable, urllib.error.URLError, OSError) as e:
        return 503, {"error": f"The voice engine did not answer: {getattr(e, 'reason', e)}"}
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, "a.wav"), os.path.join(d, "a.m4a")
        with open(src, "wb") as f:
            f.write(wav)
        r = subprocess.run(["/usr/bin/afconvert", "-f", "m4af", "-d", "aac", src, out], capture_output=True, timeout=60)
        if r.returncode != 0:
            return 500, {"error": "Could not convert the audio"}
        with open(out, "rb") as f:
            data = f.read()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return 200, data


def _check_clone(eo):
    """An OmniVoice server started before voice cloning was added does not know "me:<lang>": restart it once."""
    try:
        with urllib.request.urlopen(eo.URL + "/ping", timeout=3) as r:
            if json.load(r).get("clone"):
                return
    except (urllib.error.URLError, OSError, ValueError):
        pass
    subprocess.run(["/usr/bin/pkill", "-f", "omnivoice/speak_server.py"], capture_output=True)
    time.sleep(2)
    eo.ensure_server()


def view():
    return {"voices": voices(), "candidates": [{k: c.get(k) for k in ("id", "title", "start", "dur", "score", "text", "lang")}
                                                for c in candidates()],
            "scan": dict(_scan), "greeting": GREETING, "engine": os.path.exists(WHISPER)}


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["scan"]:
        print(json.dumps(scan(), ensure_ascii=False, indent=1))
    elif cmd == ["say"] and len(sys.argv) > 2:
        code, out = say(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "en")
        if code == 200:
            p = os.path.join(tempfile.gettempdir(), "aitatsuki-say.m4a")
            open(p, "wb").write(out)
            print(p)
        else:
            print(code, out)
    elif cmd == ["status"]:
        print(json.dumps(view(), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
