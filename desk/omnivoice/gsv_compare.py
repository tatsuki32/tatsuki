"""Say the same test sentences with several trained GPT weights, so they can be compared (aitatsuki_train.py pick).

Runs in desk/omnivoice/engine/gsv, from engine/gptsovits. Nothing leaves the Mac.
  python gsv_compare.py <out folder> <sentences.json> <weights.ckpt> [<weights.ckpt> ...]
Writes <out>/<weights name>/<n>.wav (32 kHz). The SoVITS part and the reference piece are the ones the voice uses.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import speak_gsv  # noqa: E402  (moves into engine/gptsovits)

out, sents_file, weights = sys.argv[1], sys.argv[2], sys.argv[3:]
with open(sents_file, encoding="utf-8") as f:
    sents = json.load(f)
t = speak_gsv.tts()
for w in weights:
    t.init_t2s_weights(w)
    d = os.path.join(out, os.path.splitext(os.path.basename(w))[0] + "-" + os.path.basename(os.path.dirname(w)))
    os.makedirs(d, exist_ok=True)
    for i, s in enumerate(sents):
        with open(os.path.join(d, f"{i:02d}.wav"), "wb") as f:
            f.write(speak_gsv.speak(s, "ja"))
    print("said", d, flush=True)
