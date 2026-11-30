"""AI Tatsuki's voice on MLX (Apple's own machine-learning engine): the same OmniVoice model through mlx-audio.

About 4x faster than the PyTorch server (speak_server.py) on this Mac: a 15 s reference voice made one Japanese sentence in
3.7 s at 8 steps and 1.9 s at 4 steps, against 14 s and 7.1 s (2026-11-30). Runs in desk/omnivoice/engine/mlx
(Python 3.11, mlx-audio 0.6.5; weights mlx-community/OmniVoice-bf16 in engine/hf). Listens on 127.0.0.1 only and quits by
itself after IDLE seconds without a request. Nothing leaves the Mac.

  POST /speak {"text", "voice": "me:ja"|"me:en", "lang", "steps"} -> WAV (16-bit mono)
  GET  /ping -> {"ok": true, "clone": true, "mlx": true}
"""
import io
import json
import os
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "engine")
os.environ.setdefault("HF_HOME", os.path.join(ENGINE, "hf"))
PORT = int(os.environ.get("OMNIVOICE_MLX_PORT", "8776"))
# a secret the Desk hands over when it starts this server; a request without it is not answered, so another program that
# took this port first cannot pose as the voice engine to the Desk, and this one answers only the Desk
TOKEN = os.environ.get("OMNIVOICE_MLX_TOKEN", "")
IDLE = 1800
ME_DIR = os.path.join(os.environ.get("AITATSUKI_DIR") or os.path.join(os.path.dirname(HERE), "data", "aitatsuki"), "voice")
_model = None
_prompts = {}
_lock = threading.Lock()
_load_lock = threading.Lock()
_last = time.time()


def model():
    global _model
    with _load_lock:  # loaded once, even when the first request comes while it is loading
        if _model is None:
            from mlx_audio.tts.utils import load_model
            _model = load_model("mlx-community/OmniVoice-bf16")
    return _model


def prompt(lang):
    """(reference tokens, reference words) for the picked clip; made again only when the clip changes."""
    from mlx_audio.tts.models.omnivoice.utils import create_voice_clone_prompt
    if lang not in ("ja", "en"):
        raise ValueError("unknown voice")
    wav = os.path.join(ME_DIR, lang + ".wav")
    stamp = os.path.getmtime(wav)
    hit = _prompts.get(lang)
    if hit and hit[0] == stamp:
        return hit[1], hit[2]
    with open(os.path.join(ME_DIR, lang + ".json"), encoding="utf-8") as f:
        text = json.load(f).get("text") or None
    toks = create_voice_clone_prompt(wav, tokenizer=model().audio_tokenizer, max_duration_s=20.0)
    _prompts[lang] = (stamp, toks, text)
    return toks, text


def wav_bytes(samples, rate):
    import numpy as np
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def speak(text, voice, lang=None, steps=None):
    import numpy as np
    text = " ".join(str(text or "").split())[:1200]
    if not text:
        raise ValueError("no text")
    if not str(voice).startswith("me:"):
        raise ValueError("only Tatsuki's voice here")
    with _lock:
        toks, ref_text = prompt(voice[3:])
        out = list(model().generate(text=text, language=lang or "None", ref_tokens=toks, ref_text=ref_text,
                                    num_steps=int(steps or 4)))
    audio = np.concatenate([np.array(o.audio, dtype=np.float32).reshape(-1) for o in out])
    return wav_bytes(audio, out[0].sample_rate)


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
            # proves this server knows the secret without sending it: HMAC of the Desk's random nonce
            import hashlib
            import hmac
            nonce = self.path.split("=", 1)[1][:128]
            proof = hmac.new(TOKEN.encode(), nonce.encode(), hashlib.sha256).hexdigest()
            return self._send(200, json.dumps({"ok": True, "loaded": _model is not None, "mlx": True, "proof": proof}).encode())
        self._send(404, b"{}")

    def do_POST(self):
        global _last
        _last = time.time()
        if self.path != "/speak" or self.headers.get("Origin") or not TOKEN or self.headers.get("X-Token") != TOKEN:
            return self._send(404, b"{}")
        try:
            rec = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
            out = speak(rec.get("text"), rec.get("voice") or "", rec.get("lang"), rec.get("steps"))
        except Exception as e:  # noqa: BLE001 -- the Desk falls back to the PyTorch server
            return self._send(500, json.dumps({"error": str(e)[:200]}).encode())
        _last = time.time()
        self._send(200, out, "audio/wav")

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
    threading.Thread(target=model, daemon=True).start()  # load while the first request is on its way
    threading.Thread(target=idle_watch, args=(srv,), daemon=True).start()
    print("speak_mlx on", PORT, file=sys.stderr)
    srv.serve_forever()
