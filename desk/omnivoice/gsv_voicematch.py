"""How much each candidate piece sounds like Tatsuki: cosine of speaker vectors (ERes2NetV2, the model GPT-SoVITS ships).

Runs in desk/omnivoice/engine/gsv, from engine/gptsovits. Nothing leaves the Mac.
  python gsv_voicematch.py <candidate wav folder> <out.json> <reference: a wav folder, or a file listing candidate names>
A folder reference (his clean video pieces) is compared as it is. A list names candidates that are surely him in the
same kind of recording (his own microphone in an online meeting, where the other people are on a separate track);
it matters because a meeting microphone and a video sound so different that the video voice cannot pick him out.
The vectors are kept (<out>.pt) so a new reference only needs `--again`. Out: {"scores": {name: cosine}, "reference": [...]}.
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

cand_dir, out, ref_arg = sys.argv[1:4]
again = "--again" in sys.argv
_sv = None


def vec(path):
    global _sv
    if _sv is None:
        from sv import SV
        _sv = SV("cpu", False)
    wav, rate = torchaudio.load(path)
    wav = wav.mean(0)
    if rate != 16000:
        wav = torchaudio.functional.resample(wav, rate, 16000)
    e = _sv.compute_embedding3(wav.unsqueeze(0))[0]
    return e / e.norm()


store = out + ".pt"
if again and os.path.exists(store):
    vecs = torch.load(store, weights_only=True)
else:
    vecs = {}
    for f in sorted(os.listdir(cand_dir)):
        if f.endswith(".wav"):
            try:
                vecs[f] = vec(os.path.join(cand_dir, f))
            except Exception:  # noqa: BLE001 -- a broken piece is just left out
                pass
    torch.save(vecs, store)

if os.path.isdir(ref_arg):
    refs = [vec(os.path.join(ref_arg, f)) for f in sorted(os.listdir(ref_arg)) if f.endswith(".wav")]
else:
    with open(ref_arg) as fh:
        names = [x.strip() for x in fh if x.strip() in vecs]
    refs = [vecs[n] for n in names]
ref = torch.stack(refs).mean(0)
ref = ref / ref.norm()
scores = {n: round(float(v @ ref), 4) for n, v in vecs.items()}
self_scores = sorted(round(float(r @ ref), 4) for r in refs)
with open(out, "w") as fh:
    json.dump({"scores": scores, "reference": self_scores}, fh)
print("scored", len(scores), "reference median", self_scores[len(self_scores) // 2])
