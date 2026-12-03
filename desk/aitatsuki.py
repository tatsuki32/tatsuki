"""AI Tatsuki, step 1: Tatsuki's own voice.

Finds 20-second stretches where only Tatsuki speaks in the Transcribe recordings (meeting mode keeps his microphone on its own
track; in-person recordings are skipped because other people share that microphone) and in audio or video files he adds
(his own YouTube videos, downloaded from YouTube Studio), lets him listen and pick one per language,
and then speaks any sentence in a voice like his with OmniVoice (desk/omnivoice/speak_server.py, voice "me:<lang>").
Everything stays on this Mac: the clips, the reference voice and the sentences. Standard library only (Python 3.9).

Data: desk/data/aitatsuki/ (kept out of the GitHub backups)
  candidates.json   the clips found, with whisper's words and language
  settings.json     {"length": seconds of the picked clip the voice is copied from (8, 12, 15 or 20)}
  sources/<id>.pcm  added files as 16 kHz mono PCM, sources/<id>.json their name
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
SRC_DIR = os.path.join(DATA, "sources")
ENGINE = os.path.join(ROOT, "transcribe", "engine")
WHISPER = os.path.join(ENGINE, "whisper-cli")
WMODEL = os.path.join(ENGINE, "models", "ggml-large-v3-turbo.bin")

RATE = 16000
FRAME = RATE // 10          # 100 ms
WIN = 20                    # seconds per candidate; the voice is copied from its first `length` seconds
LENGTHS = (8, 12, 15, 20)   # OmniVoice warns past 20 s: slower and worse copies
DEFAULT_LENGTH = 15
# seconds to make one short sentence with each length (measured on this Mac, M-series, num_step 8; 2026-11-30)
SPEED = {8: 7, 12: 10, 15: 14, 20: 19}
# how finely OmniVoice draws each sentence: time grows with the steps (15 s voice: 8 -> 14 s, 6 -> 10.5 s, 4 -> 7.1 s,
# 3 -> 5.4 s for a 2.8 s sentence; measured 2026-11-30)
STEPS = (3, 4, 6, 8)
DEFAULT_STEPS = 4  # Fast: about 2.2 s a sentence with MLX (Best 8 is about 4.6 s). Picked by Tatsuki 2026-11-30
# the same model on MLX (desk/omnivoice/speak_mlx.py) is about 4x faster: 3.7 s at 8 steps, 1.9 s at 4
MLX_PY = os.path.join(ROOT, "omnivoice", "engine", "mlx", "bin", "python")
MLX_WEIGHTS = os.path.join(ROOT, "omnivoice", "engine", "hf", "hub", "models--mlx-community--OmniVoice-bf16")
MLX_PORT = int(os.environ.get("OMNIVOICE_MLX_PORT", "8776"))
MLX_URL = f"http://127.0.0.1:{MLX_PORT}"
ENGINES = ("omni", "trained")
GSV_PY = os.path.join(ROOT, "omnivoice", "engine", "gsv", "bin", "python")
GSV_DIR = os.path.join(ROOT, "omnivoice", "engine", "gptsovits")
GSV_PORT = int(os.environ.get("AITATSUKI_GSV_PORT", "8775"))
GSV_URL = f"http://127.0.0.1:{GSV_PORT}"
# short answers made in his voice ahead of time, played the moment he finishes talking while Claude thinks
FILLERS = {"ja": ["うん。", "ちょっと考えるね。", "えっとね。"], "en": ["Mm.", "Let me think."]}
# the first words of every answer come from this list (aitatsuki_talk.RULES), made ahead in his voice, so the answer starts
# the moment its first line arrives instead of waiting for the voice engine (2026-12-03: "the lag is not usable")
OPENERS = {"ja": ["おけ。", "なるほどね。", "いいね！", "うんうん。", "そうだね。", "たしかに。", "あー、わかる。", "へえ、そうなんだ。",
                  "まじか。", "うーん、そうだなあ。", "それな。", "いい質問だね。"],
           "en": ["Got it.", "I see.", "Nice!", "Right.", "Hmm, let me think.", "Oh, really?", "Good question."]}
MAX_PER_SESSION = 2
MAX_PER_FILE = 5
FILE_MAX = 4 * 1024 ** 3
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


def _floor(levels, q=5):
    """The room's own level: the quietest fifth by default. A finished video has its pauses cut short, so there it is the
    quietest twentieth (q=20), or speech itself counts as the floor and no clip passes."""
    s = sorted(levels)
    return s[len(s) // q] if s else 0


def windows(rms, peak, other=None, clip=WIN, most=MAX_PER_SESSION, q=5):
    """Best clip-long windows where the mic is voiced most of the time, nothing clips and (meetings) the other side is quiet.
    Returns [(score, start_frame)], best first, not overlapping."""
    n = clip * 10
    if len(rms) < n:
        return []
    th = max(250, _floor(rms, q) * 3)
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
        if len(picked) >= most:
            break
    return picked


def _pcm_of(kind, sid):
    if kind == "file":
        return os.path.join(SRC_DIR, sid + ".pcm")
    return os.path.join(SESSIONS, sid, "audio.pcm")


def _sources():
    """(kind, id, title, mic pcm, other-side pcm or None, created): recordings where the mic holds only Tatsuki, and added files."""
    out = []
    try:
        for name in sorted(os.listdir(SRC_DIR)):
            sid = name[:-5]
            if name.endswith(".json") and ID_RE.match(sid) and os.path.exists(_pcm_of("file", sid)):
                m = _read_json(os.path.join(SRC_DIR, name), {})
                out.append(("file", sid, str(m.get("name") or "File")[:80], _pcm_of("file", sid), None, m.get("at") or 0))
    except OSError:
        pass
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
        out.append(("rec", sid, str(meta.get("title") or "")[:80], mic, them if them and os.path.exists(them) else None, meta.get("created") or 0))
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
    for kind, sid, title, mic, them, created in _sources():
        rms, peak = _levels(mic)
        other = _levels(them)[0] if them else None
        for score, start in windows(rms, peak, other, most=MAX_PER_FILE if kind == "file" else MAX_PER_SESSION, q=20 if kind == "file" else 5):
            found.append({"id": f"{sid}-{start // 10}", "kind": kind, "sid": sid, "title": title, "start": start // 10, "dur": WIN,
                          "score": score, "created": created})
    # added files first (he added them to be used), then the cleanest recordings
    found.sort(key=lambda c: (c["kind"] != "file", -c["score"], -c["created"]))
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


def clip_wav(c, dur=None):
    return _wav(_cut(_pcm_of(c.get("kind"), c["sid"]), c["start"], dur or c["dur"]))


def clip(cid):
    c = _find(str(cid or ""))
    if not c or not ID_RE.match(c.get("sid", "")):
        return 404, {"error": "not found"}
    return 200, clip_wav(c)


# ---------- the picked voice ----------

def settings():
    v = _read_json(os.path.join(DATA, "settings.json"), {})
    return {"length": v.get("length") if v.get("length") in LENGTHS else DEFAULT_LENGTH,
            "steps": v.get("steps") if v.get("steps") in STEPS else DEFAULT_STEPS,
            "engine": v.get("engine") if v.get("engine") in ENGINES else "omni"}


def _save_setting(**kw):
    """settings.json is shared with desk/aitatsuki_talk.py: change only the keys given."""
    path = os.path.join(DATA, "settings.json")
    cur = _read_json(path, {})
    cur.update(kw)
    _write_json(path, cur)


def set_engine(engine):
    """omni: OmniVoice copies one picked clip. trained: GPT-SoVITS taught on minutes of his speech (desk/aitatsuki_train.py)."""
    if engine not in ENGINES:
        return 400, {"error": "bad engine"}
    if engine == "trained" and not gsv_ready():
        return 409, {"error": "The trained voice is not made yet"}
    _save_setting(engine=engine)
    return 200, view()


def set_steps(steps):
    try:
        steps = int(steps)
    except (TypeError, ValueError):
        return 400, {"error": "bad steps"}
    if steps not in STEPS:
        return 400, {"error": "bad steps"}
    _save_setting(steps=steps)
    warm()
    return 200, view()


def voices():
    out = {}
    for lang in LANGS:
        info = _read_json(os.path.join(VOICE_DIR, lang + ".json"), None)
        if info and os.path.exists(os.path.join(VOICE_DIR, lang + ".wav")):
            out[lang] = {"from": info.get("from"), "at": info.get("at"), "text": info.get("text", ""), "length": info.get("length")}
    return out


def _save_voice(c, lang, length):
    """The first `length` seconds of a clip become the reference voice; whisper writes down exactly those words."""
    data = clip_wav(c, length)
    os.makedirs(VOICE_DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(VOICE_DIR, lang + ".wav"), "wb") as f:
        f.write(data)
    text = _whisper(data)[0] or c.get("text") or ""
    _write_json(os.path.join(VOICE_DIR, lang + ".json"), {"text": text, "from": c["id"], "at": time.time(), "length": length,
                                                          "src": {k: c.get(k) for k in ("kind", "sid", "start", "title")}})


def use_recording(vid):
    """Tatsuki read aloud into the mic on purpose (the "Record my voice" button, desk/voice.py recording `vid`):
    the clean speech from it becomes the reference voice. A quiet room and only his voice give the closest copy."""
    import voice
    try:
        folder = voice._folder(str(vid or ""))
    except voice.VoiceError:
        return 404, {"error": "That recording is gone. Record again."}
    if not os.path.isdir(folder):
        return 404, {"error": "That recording is gone. Record again."}
    voice._touch(os.path.join(folder, "mic-stop"))
    voice._wait_stopped(folder)
    try:
        with open(os.path.join(folder, "audio.pcm"), "rb") as f:
            raw = f.read()
    except OSError:
        raw = b""
    finally:
        import shutil
        shutil.rmtree(folder, ignore_errors=True)
    raw = raw[: len(raw) // 2 * 2]
    step = RATE // 10 * 2  # 0.1 s
    levels = [audioop.rms(raw[i:i + step], 2) for i in range(0, len(raw) - step + 1, step)]
    if not levels or max(levels) < 300:
        return 400, {"error": "Nothing was heard. Speak a little closer to the Mac and try again."}
    floor = sorted(levels)[len(levels) // 10]
    loud = [i for i, v in enumerate(levels) if v > max(floor * 3, 400)]
    first, last = loud[0], loud[-1]
    start = max(0, first - 2)  # a little air before the first word
    length = settings()["length"]
    end = min(len(levels), last + 3, start + length * 10)
    if (end - start) < 60:
        return 400, {"error": "That was too short. Read for at least 10 seconds."}
    data = _wav(raw[start * step:end * step])
    peak = audioop.max(raw[start * step:end * step], 2)
    text, lang = _whisper(data)
    lang = lang if lang in LANGS else "ja"
    os.makedirs(VOICE_DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(VOICE_DIR, lang + ".wav"), "wb") as f:
        f.write(data)
    _write_json(os.path.join(VOICE_DIR, lang + ".json"), {"text": text, "from": "mic-" + str(int(time.time())), "at": time.time(),
                                                          "length": round((end - start) / 10, 1), "src": {"kind": "mic"}})
    out = view()
    out["recorded"] = {"lang": lang, "seconds": round((end - start) / 10, 1), "text": text, "clipped": peak >= 32000}
    return 200, out


def use(cid, lang=None):
    """Make a candidate the reference voice for its language (or the one asked for)."""
    c = _find(str(cid or ""))
    if not c:
        return 404, {"error": "not found"}
    lang = lang if lang in LANGS else (c.get("lang") if c.get("lang") in LANGS else "ja")
    _save_voice(c, lang, settings()["length"])
    return 200, view()


def set_length(length):
    """A new length re-cuts the voices already picked from the same clips."""
    try:
        length = int(length)
    except (TypeError, ValueError):
        return 400, {"error": "bad length"}
    if length not in LENGTHS:
        return 400, {"error": "bad length"}
    _save_setting(length=length)
    for lang in LANGS:
        info = _read_json(os.path.join(VOICE_DIR, lang + ".json"), None)
        src = (info or {}).get("src") or {}
        if info and info.get("length") != length and src.get("sid") and ID_RE.match(src["sid"]) and os.path.exists(_pcm_of(src.get("kind"), src["sid"])):
            _save_voice({**src, "id": info.get("from"), "dur": WIN, "text": info.get("text")}, lang, length)
    return 200, view()


# ---------- added files (his own YouTube videos, downloaded from YouTube Studio) ----------

def add_file(stream, n, name):
    """An audio or video file -> 16 kHz mono PCM in sources/, then a new look for clips. The file itself is not kept."""
    if n <= 0:
        return 400, {"error": "Empty file"}
    if n > FILE_MAX:
        return 413, {"error": "A file can be up to 4 GB"}
    name = os.path.basename(str(name or "File"))[:120]
    ext = os.path.splitext(name)[1].lower()[:6] or ".bin"
    os.makedirs(SRC_DIR, mode=0o700, exist_ok=True)
    h = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=SRC_DIR) as d:
        raw, out = os.path.join(d, "in" + ext), os.path.join(d, "out.wav")
        with open(raw, "wb") as f:
            left = n
            while left > 0:
                b = stream.read(min(1 << 20, left))
                if not b:
                    break
                h.update(b)
                f.write(b)
                left -= len(b)
        if left:
            return 400, {"error": "The upload stopped part way"}
        sid = h.hexdigest()[:32]
        if os.path.exists(_pcm_of("file", sid)):
            return 200, {**view(), "added": False}
        r = subprocess.run(["/usr/bin/afconvert", "-f", "WAVE", "-d", f"LEI16@{RATE}", "-c", "1", raw, out], capture_output=True, timeout=1800)
        if r.returncode != 0 or not os.path.exists(out):
            return 415, {"error": "Could not read the sound. Use MP4, MOV, M4A, MP3 or WAV"}
        if not _wav_to_pcm(out, _pcm_of("file", sid)):
            return 415, {"error": "Could not read the sound. Use MP4, MOV, M4A, MP3 or WAV"}
    _write_json(os.path.join(SRC_DIR, sid + ".json"), {"name": name, "at": time.time()})
    start_scan()
    return 200, {**view(), "added": True}


def _wav_to_pcm(src, dst):
    """Copy the samples of afconvert's WAV out (it may write WAVE_FORMAT_EXTENSIBLE, which the wave module refuses)."""
    import struct
    with open(src, "rb") as f:
        if f.read(12)[8:12] != b"WAVE":
            return False
        while True:
            head = f.read(8)
            if len(head) < 8:
                return False
            kind, size = head[:4], struct.unpack("<I", head[4:])[0]
            if kind == b"data":
                break
            f.seek(size + (size & 1), 1)
        with open(dst, "wb") as out:
            left = size
            while left > 0:
                b = f.read(min(1 << 20, left))
                if not b:
                    break
                out.write(b)
                left -= len(b)
    return True


def remove_file(sid):
    sid = str(sid or "")
    if not ID_RE.match(sid):
        return 400, {"error": "bad id"}
    for ext in (".pcm", ".json"):
        try:
            os.remove(os.path.join(SRC_DIR, sid + ext))
        except OSError:
            pass
    items = [c for c in candidates() if c.get("sid") != sid]
    _write_json(os.path.join(DATA, "candidates.json"), {"at": time.time(), "items": items})
    return 200, view()


def files():
    out = []
    for kind, sid, title, *_rest in _sources():
        if kind == "file":
            out.append({"id": sid, "name": title})
    return out


# ---------- speaking ----------

def _omni():
    sys.path.insert(0, ROOT)
    import eo_tts
    return eo_tts


def say(text, lang="en", make=True):
    """One sentence in Tatsuki's voice -> m4a bytes. Made once, then kept. make=False only returns what is already made."""
    text = " ".join(str(text or "").split())[:600]
    lang = lang if lang in LANGS else "en"
    if not text:
        return 400, {"error": "No text"}
    v = voices()
    vlang = lang if lang in v else next(iter(v), None)  # one picked clip can speak the other language too
    if not vlang:
        return 409, {"error": "Pick your voice first"}
    st = settings()
    steps = st["steps"]
    trained = st["engine"] == "trained" and gsv_ready()
    stamp = gsv_stamp() if trained else int(os.path.getmtime(os.path.join(VOICE_DIR, vlang + ".wav")))
    key = f"gsv|{lang}|{stamp}|{text}" if trained else f"{vlang}|{lang}|{stamp}|{steps}|{text}"
    h = hashlib.sha256(key.encode()).hexdigest()
    path = os.path.join(SAY_DIR, h[:2], h + ".m4a")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return 200, f.read()
    if not make:
        return 404, {"error": "not made yet"}
    wav = _gsv_take(text, lang) if trained else None
    if wav is None:
        wav = _mlx_speak(text, vlang, lang, steps)
    if wav is None:
        eo = _omni()
        try:
            eo.ensure_server()
            _check_clone(eo)
            req = urllib.request.Request(eo.URL + "/speak", data=json.dumps({"text": text, "voice": "me:" + vlang, "lang": lang, "steps": steps}).encode(),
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


_warm = {"at": 0, "running": False}


def warm():
    """Wake the voice engine and make the short fillers, in the background, so the first answer does not wait for it.
    At most once every 10 minutes (the engine sleeps after 30 idle minutes)."""
    if _warm["running"] or time.time() - _warm["at"] < 600 or not voices():
        return

    def run():
        _warm.update(running=True, at=time.time())
        try:
            for table in (FILLERS, OPENERS):
                for lang, words in table.items():
                    for w in words:
                        say(w, lang)
        except Exception:  # noqa: BLE001 -- warming is only a convenience
            pass
        finally:
            _warm["running"] = False
    threading.Thread(target=run, daemon=True).start()


def filler(lang):
    """One of the ready-made short answers, chosen at random; 404 until they are made."""
    import random
    lang = lang if lang in FILLERS else "ja"
    words = list(FILLERS[lang])
    random.shuffle(words)
    for w in words:
        code, out = say(w, lang, make=False)
        if code == 200:
            return 200, out
    return 404, {"error": "not ready"}


def _mlx_token():
    """The secret shared with speak_mlx.py, kept on this Mac only (0600); made once."""
    path = os.path.join(DATA, ".mlx-token")
    try:
        with open(path, encoding="utf-8") as f:
            t = f.read().strip()
            if len(t) >= 32:
                return t
    except OSError:
        pass
    import secrets
    t = secrets.token_hex(24)
    os.makedirs(DATA, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(t)
    return t


def mlx_installed():
    return os.path.exists(MLX_PY) and os.path.isdir(MLX_WEIGHTS)


def _mlx_ping():
    """True only when the server on the port proves it knows our secret (HMAC of a fresh random nonce), so it is the one
    the Desk started. The secret itself is never sent here; /speak carries it only after this check passed."""
    import hashlib
    import hmac
    import secrets
    tok = _mlx_token()
    nonce = secrets.token_hex(16)
    try:
        with urllib.request.urlopen(MLX_URL + "/ping?nonce=" + nonce, timeout=2) as r:
            d = json.load(r)
    except (urllib.error.URLError, OSError, ValueError):
        return False
    want = hmac.new(tok.encode(), nonce.encode(), hashlib.sha256).hexdigest()
    return d.get("mlx") is True and hmac.compare_digest(str(d.get("proof") or ""), want)


def _mlx_ensure(wait=240):
    if _mlx_ping():
        return True
    if not mlx_installed():
        return False
    home = os.path.join(ROOT, "omnivoice")
    subprocess.run(["/usr/bin/pkill", "-f", "^" + re.escape(MLX_PY) + " .*speak_mlx[.]py"], capture_output=True)  # an older one without our secret
    time.sleep(1)
    log = open(os.path.join(home, "engine", "mlx-server.log"), "ab")
    env = {**os.environ, "HF_HOME": os.path.join(home, "engine", "hf"), "HF_HUB_OFFLINE": "1", "OMNIVOICE_MLX_PORT": str(MLX_PORT),
           "OMNIVOICE_MLX_TOKEN": _mlx_token()}
    subprocess.Popen([MLX_PY, os.path.join(home, "speak_mlx.py")], cwd=home, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                     start_new_session=True, env=env)
    end = time.time() + wait
    while time.time() < end:
        time.sleep(1)
        if _mlx_ping():
            return True
    return False


def _mlx_speak(text, vlang, lang, steps):
    """WAV bytes from the MLX server, or None (then the PyTorch server is used)."""
    if not _mlx_ensure() or not _mlx_ping():  # proven just before the secret goes with the sentence
        return None
    req = urllib.request.Request(MLX_URL + "/speak", data=json.dumps({"text": text, "voice": "me:" + vlang, "lang": lang, "steps": steps}).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": _mlx_token()})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read()
    except (urllib.error.URLError, OSError):
        return None


def _gsv_token():
    """The trained-voice server's own secret (not the MLX one), so a program posing as one server cannot relay the
    handshake to the other and learn the secret."""
    path = os.path.join(DATA, ".gsv-token")
    try:
        with open(path, encoding="utf-8") as f:
            t = f.read().strip()
            if len(t) >= 32:
                return t
    except OSError:
        pass
    import secrets
    t = secrets.token_hex(24)
    os.makedirs(DATA, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(t)
    return t


def gsv_weights():
    import glob
    return (glob.glob(os.path.join(GSV_DIR, "SoVITS_weights_v2ProPlus", "tatsuki*.pth")),
            glob.glob(os.path.join(GSV_DIR, "GPT_weights_v2ProPlus", "tatsuki*.ckpt")))


def gsv_ready():
    sov, gpt = gsv_weights()
    return os.path.exists(GSV_PY) and bool(sov) and bool(gpt)


def gsv_stamp():
    sov, gpt = gsv_weights()
    return int(max(os.path.getmtime(f) for f in sov + gpt)) if sov and gpt else 0


def _gsv_ping():
    """True only when the server on the port proves it knows our secret (same handshake as the MLX one)."""
    import hmac
    import secrets
    tok = _gsv_token()
    nonce = secrets.token_hex(16)
    try:
        with urllib.request.urlopen(GSV_URL + "/ping?nonce=" + nonce, timeout=2) as r:
            d = json.load(r)
    except (urllib.error.URLError, OSError, ValueError):
        return False
    want = hmac.new(tok.encode(), ("gsv|" + nonce).encode(), hashlib.sha256).hexdigest()
    return d.get("gsv") is True and hmac.compare_digest(str(d.get("proof") or ""), want)


def _gsv_ensure(wait=240):
    if _gsv_ping():
        return True
    if not gsv_ready():
        return False
    home = os.path.join(ROOT, "omnivoice")
    subprocess.run(["/usr/bin/pkill", "-f", "^" + re.escape(GSV_PY) + " .*speak_gsv[.]py"], capture_output=True)
    time.sleep(1)
    log = open(os.path.join(home, "engine", "gsv-server.log"), "ab")
    env = {**os.environ, "AITATSUKI_GSV_PORT": str(GSV_PORT), "AITATSUKI_GSV_TOKEN": _gsv_token()}
    subprocess.Popen([GSV_PY, os.path.join(home, "speak_gsv.py")], cwd=home, stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                     start_new_session=True, env=env)
    end = time.time() + wait
    while time.time() < end:
        time.sleep(1)
        if _gsv_ping():
            return True
    return False


def _gsv_speak(text, lang, seed=1234):
    """WAV bytes in the trained voice, or None (then OmniVoice speaks). Another seed gives another take of the same words."""
    if not _gsv_ensure() or not _gsv_ping():
        return None
    req = urllib.request.Request(GSV_URL + "/speak", data=json.dumps({"text": text, "lang": lang, "seed": seed}).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": _gsv_token()})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read()
    except (urllib.error.URLError, OSError):
        return None


def _wav_seconds(wav):
    import io
    import wave
    try:
        with wave.open(io.BytesIO(wav)) as w:
            return w.getnframes() / w.getframerate()
    except (wave.Error, EOFError):
        return 0.0


def _gsv_take(text, lang):
    """A take in the trained voice that is not far longer than the words need: a take that babbles or repeats comes out
    several times too long (2026-12-03: 「へえ、そうなんだ。」 came out 5.9 s). Up to 3 takes; the shortest is kept."""
    most = 1.2 + 0.3 * len(text) if lang == "ja" else 1.2 + 0.1 * len(text)
    best = None
    for i in range(3):
        wav = _gsv_speak(text, lang, seed=1234 + i * 7919)
        if wav is None:
            break
        sec = _wav_seconds(wav)
        if best is None or sec < best[0]:
            best = (sec, wav)
        if sec <= most:
            break
    return best[1] if best else None


def _check_clone(eo):
    """An OmniVoice server started before voice cloning was added does not know "me:<lang>": restart it once."""
    try:
        with urllib.request.urlopen(eo.URL + "/ping", timeout=3) as r:
            if json.load(r).get("clone"):
                return
    except (urllib.error.URLError, OSError, ValueError):
        pass
    subprocess.run(["/usr/bin/pkill", "-f", "^" + re.escape(_omni().PY) + " .*speak_server[.]py"], capture_output=True)
    time.sleep(2)
    eo.ensure_server()


MODEL = os.path.join(DATA, "3d", "tatsuki.vrm")


def model_stamp():
    """The 3D model's version (its time), or None when there is none yet."""
    try:
        return str(int(os.path.getmtime(MODEL)))
    except OSError:
        return None


def model_file():
    try:
        with open(MODEL, "rb") as f:
            return 200, f.read()
    except OSError:
        return 404, {"error": "no model yet"}


def view():
    return {"voices": voices(), "candidates": [{k: c.get(k) for k in ("id", "kind", "title", "start", "dur", "score", "text", "lang")}
                                                for c in candidates()],
            "files": files(), "settings": settings(), "model": model_stamp(), "lengths": list(LENGTHS), "speed": SPEED, "steps": list(STEPS), "mlx": mlx_installed(), "trained": gsv_ready(),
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
