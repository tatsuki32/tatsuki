"""AI Tatsuki's trained voice: GPT-SoVITS fine-tuned on Tatsuki's own speech (desk/aitatsuki_train.py).

Runs in desk/omnivoice/engine/gsv (Python 3.11), from engine/gptsovits. Listens on 127.0.0.1 only and quits after IDLE
seconds without a request. The same secret handshake as speak_mlx.py: /ping?nonce= answers an HMAC of the nonce, and
/speak needs the X-Token header. Nothing leaves the Mac.

  POST /speak {"text", "lang"} -> WAV (16-bit mono, 32 kHz)
  POST /stream {"text", "lang"} -> raw 16-bit mono PCM, sent piece by piece as it is made (X-Rate header)
  GET  /ping?nonce=<hex> -> {"ok": true, "gsv": true, "proof": hmac}
"""
import glob
import hashlib
import hmac
import io
import json
import os
import re
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
GSV = os.path.join(HERE, "engine", "gptsovits")
os.chdir(GSV)
sys.path[:0] = [GSV, os.path.join(GSV, "GPT_SoVITS")]
PORT = int(os.environ.get("AITATSUKI_GSV_PORT", "8775"))
TOKEN = os.environ.get("AITATSUKI_GSV_TOKEN", "")
TRAIN = os.path.join(os.environ.get("AITATSUKI_DIR") or os.path.join(os.path.dirname(HERE), "data", "aitatsuki"), "train")
VERSION = "v2ProPlus"
IDLE = 1800
_tts = None
_ref = None
_lock = threading.Lock()
_load_lock = threading.Lock()
_last = time.time()


def _latest(pattern):
    """The trained weights with the most epochs (file names end in _e<epoch>_s<step>)."""
    files = glob.glob(pattern)

    def ep(f):
        m = re.search(r"[-_]e(\d+)", os.path.basename(f))
        return int(m.group(1)) if m else -1
    return max(files, key=ep) if files else None


def reference():
    """A clear 4-9 s piece of his own speech from the training set, with its words (GPT-SoVITS needs both)."""
    best = None
    with open(os.path.join(TRAIN, "list.txt"), encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("|")
            if len(parts) != 4:
                continue
            with wave.open(parts[0], "rb") as w:
                d = w.getnframes() / w.getframerate()
            if 5.0 <= d <= 9.0 and (best is None or abs(d - 7.0) < abs(best[2] - 7.0)):
                best = (parts[0], parts[3], d)
    return best


def tts():
    global _tts, _ref
    with _load_lock:
        if _tts is None:
            from TTS_infer_pack.TTS import TTS, TTS_Config
            pre = "GPT_SoVITS/pretrained_models"
            cfg = TTS_Config({"custom": {
                "device": "cpu", "is_half": False, "version": VERSION,
                "t2s_weights_path": _latest(f"GPT_weights_{VERSION}/tatsuki*.ckpt") or f"{pre}/s1v3.ckpt",
                "vits_weights_path": _latest(f"SoVITS_weights_{VERSION}/tatsuki*.pth") or f"{pre}/v2Pro/s2G{VERSION}.pth",
                "bert_base_path": f"{pre}/chinese-roberta-wwm-ext-large", "cnhuhbert_base_path": f"{pre}/chinese-hubert-base"}})
            _tts = TTS(cfg)
            _ref = reference()
    return _tts


def _inputs(text, lang, stream, seed=1234):
    ref = _ref
    lang = "ja" if lang not in ("en", "ja") else lang
    return {"text": text, "text_lang": "all_ja" if lang == "ja" else "en", "ref_audio_path": ref[0], "prompt_text": ref[1],
            "prompt_lang": "all_ja", "top_k": 15, "top_p": 1, "temperature": 1, "text_split_method": "cut5",
            "batch_size": 1, "speed_factor": 1.0, "parallel_infer": False, "repetition_penalty": 1.35,
            "streaming_mode": 3 if stream else False, "seed": seed}


def speak(text, lang, seed=1234):
    import numpy as np
    text = " ".join(str(text or "").split())[:1200]
    if not text:
        raise ValueError("no text")
    with _lock:
        t = tts()
        parts, rate = [], 32000
        for rate, audio in t.run(_inputs(text, lang, False, seed)):
            parts.append(np.asarray(audio).reshape(-1))
    pcm = np.concatenate(parts).astype("<i2").tobytes() if parts else b""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global _last
        _last = time.time()
        if self.path.startswith("/ping?nonce=") and TOKEN:
            nonce = self.path.split("=", 1)[1][:128]
            proof = hmac.new(TOKEN.encode(), ("gsv|" + nonce).encode(), hashlib.sha256).hexdigest()  # its own secret and label
            return self._send(200, json.dumps({"ok": True, "gsv": True, "loaded": _tts is not None, "proof": proof}).encode())
        self._send(404, b"{}")

    def do_POST(self):
        global _last
        _last = time.time()
        if self.path not in ("/speak", "/stream") or self.headers.get("Origin") or not TOKEN or self.headers.get("X-Token") != TOKEN:
            return self._send(404, b"{}")
        try:
            rec = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            if self.path == "/speak":
                out = speak(rec.get("text"), rec.get("lang"), int(rec.get("seed") or 1234) % 100000)
                _last = time.time()
                return self._send(200, out, "audio/wav")
            self._stream(rec)
        except Exception as e:  # noqa: BLE001 -- the Desk falls back to OmniVoice
            try:
                self._send(500, json.dumps({"error": str(e)[:200]}).encode())
            except OSError:
                pass

    def _stream(self, rec):
        import numpy as np
        text = " ".join(str(rec.get("text") or "").split())[:1200]
        with _lock:
            t = tts()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("X-Rate", "32000")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            for _rate, audio in t.run(_inputs(text, rec.get("lang"), True)):
                self.wfile.write(np.asarray(audio).reshape(-1).astype("<i2").tobytes())
                self.wfile.flush()

    def log_message(self, *a):
        pass


def idle_watch(server):
    while True:
        time.sleep(60)
        if time.time() - _last > IDLE:
            server.shutdown()
            return


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    threading.Thread(target=tts, daemon=True).start()
    threading.Thread(target=idle_watch, args=(srv,), daemon=True).start()
    print("speak_gsv on", PORT, file=sys.stderr)
    srv.serve_forever()
