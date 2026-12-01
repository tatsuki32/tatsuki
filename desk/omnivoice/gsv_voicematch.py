"""How much each candidate piece sounds like Tatsuki: cosine of speaker vectors (ERes2NetV2, the model GPT-SoVITS ships).

Runs in desk/omnivoice/engine/gsv, from engine/gptsovits. Nothing leaves the Mac.
  python speak... gsv_voicematch.py <reference wav folder> <candidate wav folder> <out.json>
The reference is the mean vector of his clean pieces (his YouTube videos). Out: {"<file name>": cosine}.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GSV = os.path.join(HERE, "engine", "gptsovits")
os.chdir(GSV)
sys.path[:0] = [GSV, os.path.join(GSV, "GPT_SoVITS")]

import torch  # noqa: E402
import torchaudio  # noqa: E402
from sv import SV  # noqa: E402

ref_dir, cand_dir, out = sys.argv[1:4]
sv = SV("cpu", False)


def vec(path):
    wav, rate = torchaudio.load(path)
    wav = wav.mean(0)
    if rate != 16000:
        wav = torchaudio.functional.resample(wav, rate, 16000)
    e = sv.compute_embedding3(wav.unsqueeze(0))[0]
    return e / e.norm()


refs = [vec(os.path.join(ref_dir, f)) for f in sorted(os.listdir(ref_dir)) if f.endswith(".wav")]
ref = torch.stack(refs).mean(0)
ref = ref / ref.norm()
scores = {}
for f in sorted(os.listdir(cand_dir)):
    if f.endswith(".wav"):
        try:
            scores[f] = round(float(vec(os.path.join(cand_dir, f)) @ ref), 4)
        except Exception:  # noqa: BLE001 -- a broken piece is just left out
            pass
self_scores = sorted(round(float(r @ ref), 4) for r in refs)
with open(out, "w") as fh:
    json.dump({"scores": scores, "reference": self_scores}, fh)
print("scored", len(scores), "reference median", self_scores[len(self_scores) // 2])
