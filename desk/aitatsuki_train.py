"""AI Tatsuki, voice training: teach a voice model Tatsuki's own voice from many minutes of him speaking.

OmniVoice (desk/aitatsuki.py) copies one ~15 s clip. For a closer voice, GPT-SoVITS is fine-tuned on 10-30 minutes of
his speech (MIT licence, Japanese and English). Everything stays on this Mac, under desk/data/aitatsuki/train/:

  raw/<name>.wav     32 kHz mono sound of a video or recording of his own, raw/<name>.json whisper's timed words
  wavs/<name>-NNN.wav  the cut pieces, 3-10 s each
  list.txt           one line per piece: wav|tatsuki|ja|words  (the GPT-SoVITS list format)

  python3 desk/aitatsuki_train.py add <video or audio file>   take the sound out and write it down with whisper
  python3 desk/aitatsuki_train.py dataset                      cut every raw file into pieces and write list.txt
  python3 desk/aitatsuki_train.py status                       minutes gathered
"""
import json
import os
import re
import subprocess
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
TRAIN = os.path.join(os.environ.get("AITATSUKI_DIR") or os.path.join(HERE, "data", "aitatsuki"), "train")
RAW, WAVS = os.path.join(TRAIN, "raw"), os.path.join(TRAIN, "wavs")
ENGINE = os.path.join(HERE, "transcribe", "engine")
WHISPER, WMODEL = os.path.join(ENGINE, "whisper-cli"), os.path.join(ENGINE, "models", "ggml-large-v3-turbo.bin")
RATE = 32000
MIN_S, MAX_S = 3.0, 10.0
NAME_RE = re.compile(r"^[a-z0-9-]{1,40}$")


def _ts(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s.replace(",", "."))


def add(path, name=None):
    """Sound of one of his own videos or recordings -> raw/<name>.wav (32 kHz) and whisper's timed words."""
    name = name or re.sub(r"[^a-z0-9-]+", "-", os.path.splitext(os.path.basename(path))[0].lower()).strip("-")[:40] or "clip"
    if not NAME_RE.match(name):
        raise SystemExit("name: lowercase letters, digits and - only")
    os.makedirs(RAW, mode=0o700, exist_ok=True)
    out = os.path.join(RAW, name + ".wav")
    subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{RATE}", "-c", "1", path, out], check=True)
    low = os.path.join(RAW, name + "-16k.wav")
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", out, low], check=True)
    cmd = [WHISPER, "-m", WMODEL, "-f", low, "-l", "ja", "-t", "6", "-oj", "-of", os.path.join(RAW, name), "-np"]
    if subprocess.run(cmd, capture_output=True).returncode != 0:
        subprocess.run(cmd + ["-ng"], capture_output=True, check=True)
    os.remove(low)
    return name


def pieces(segments):
    """Whisper's timed lines -> (start, end, words) pieces of 3-10 s, joining short neighbours that follow closely."""
    out, cur = [], None
    for s in segments:
        text = " ".join(str(s.get("text") or "").split())
        if not text or text.startswith("[") or text.startswith("("):
            cur = _flush(cur, out)
            continue
        a, b = _ts(s["timestamps"]["from"]), _ts(s["timestamps"]["to"])
        if b - a > MAX_S:  # too long to learn from cleanly
            cur = _flush(cur, out)
            continue
        if cur and a - cur[1] < 0.6 and b - cur[0] <= MAX_S:
            cur = (cur[0], b, cur[2] + " " + text)
        else:
            cur = _flush(cur, out)
            cur = (a, b, text)
    _flush(cur, out)
    return out


def _flush(cur, out):
    if cur and cur[1] - cur[0] >= MIN_S:
        out.append(cur)
    return None


def dataset():
    os.makedirs(WAVS, mode=0o700, exist_ok=True)
    lines, total = [], 0.0
    for fn in sorted(os.listdir(RAW)):
        if not fn.endswith(".json"):
            continue
        name = fn[:-5]
        wav_path = os.path.join(RAW, name + ".wav")
        if not os.path.exists(wav_path):
            continue
        with open(os.path.join(RAW, fn), encoding="utf-8") as f:
            segs = json.load(f).get("transcription") or []
        with wave.open(wav_path, "rb") as w:
            rate, frames = w.getframerate(), w.readframes(w.getnframes())
        for i, (a, b, text) in enumerate(pieces(segs)):
            a, b = max(0.0, a - 0.05), b + 0.1
            chunk = frames[int(a * rate) * 2:int(b * rate) * 2]
            out = os.path.join(WAVS, f"{name}-{i:03d}.wav")
            with wave.open(out, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(chunk)
            lines.append(f"{out}|tatsuki|ja|{text}")
            total += b - a
    with open(os.path.join(TRAIN, "list.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return len(lines), total


GSV = os.path.join(HERE, "omnivoice", "engine", "gptsovits")
GSV_PY = os.path.join(HERE, "omnivoice", "engine", "gsv", "bin", "python")
VERSION = "v2ProPlus"  # the strongest of the v2 line; trains on the CPU of an M1 in hours, not days
EXP = "tatsuki"
PRE = "GPT_SoVITS/pretrained_models"


def _env(**kw):
    env = {**os.environ, "is_half": "False", "version": VERSION, "PATH": os.path.dirname(GSV_PY) + ":" + os.environ.get("PATH", ""),
           "PYTORCH_ENABLE_MPS_FALLBACK": "1", "_CUDA_VISIBLE_DEVICES": "",
           "PYTHONPATH": GSV + ":" + os.path.join(GSV, "GPT_SoVITS")}
    env.update({k: str(v) for k, v in kw.items()})
    return env


def _run(script, log, **kw):
    with open(os.path.join(TRAIN, log), "ab") as f:
        r = subprocess.run([GSV_PY, "-s", script] + kw.pop("args", []), cwd=GSV, env=_env(**kw), stdout=f, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise SystemExit(f"{script} failed: see {os.path.join(TRAIN, log)}")


def prepare():
    """GPT-SoVITS steps 1a-1c: phonemes, HuBERT features and 32 kHz copies, speaker vector, semantic tokens."""
    opt = os.path.join(GSV, "logs", EXP)
    os.makedirs(opt, exist_ok=True)
    common = {"inp_text": os.path.join(TRAIN, "list.txt"), "inp_wav_dir": "", "exp_name": EXP, "opt_dir": opt,
              "i_part": 0, "all_parts": 1}
    _run("GPT_SoVITS/prepare_datasets/1-get-text.py", "prepare.log", bert_pretrained_dir=f"{PRE}/chinese-roberta-wwm-ext-large", **common)
    os.replace(os.path.join(opt, "2-name2text-0.txt"), os.path.join(opt, "2-name2text.txt"))
    _run("GPT_SoVITS/prepare_datasets/2-get-hubert-wav32k.py", "prepare.log", cnhubert_base_dir=f"{PRE}/chinese-hubert-base",
         sv_path=f"{PRE}/sv/pretrained_eres2netv2w24s4ep4.ckpt", **common)
    _run("GPT_SoVITS/prepare_datasets/2-get-sv.py", "prepare.log", cnhubert_base_dir=f"{PRE}/chinese-hubert-base",
         sv_path=f"{PRE}/sv/pretrained_eres2netv2w24s4ep4.ckpt", **common)
    _run("GPT_SoVITS/prepare_datasets/3-get-semantic.py", "prepare.log", pretrained_s2G=f"{PRE}/v2Pro/s2G{VERSION}.pth",
         s2config_path=f"GPT_SoVITS/configs/s2{VERSION}.json", **common)
    with open(os.path.join(opt, "6-name2semantic-0.tsv"), encoding="utf-8") as f:
        rows = f.read().strip("\n")
    with open(os.path.join(opt, "6-name2semantic.tsv"), "w", encoding="utf-8") as f:
        f.write("item_name\tsemantic_audio\n" + rows + "\n")
    os.remove(os.path.join(opt, "6-name2semantic-0.tsv"))


def train_sovits(epochs=8, batch=4):
    with open(os.path.join(GSV, f"GPT_SoVITS/configs/s2{VERSION}.json"), encoding="utf-8") as f:
        data = json.load(f)
    exp = os.path.join(GSV, "logs", EXP)
    os.makedirs(os.path.join(exp, f"logs_s2_{VERSION}"), exist_ok=True)
    data["train"].update({"fp16_run": False, "batch_size": batch, "epochs": epochs, "text_low_lr_rate": 0.4,
                          "pretrained_s2G": f"{PRE}/v2Pro/s2G{VERSION}.pth", "pretrained_s2D": f"{PRE}/v2Pro/s2D{VERSION}.pth",
                          "if_save_latest": True, "if_save_every_weights": True, "save_every_epoch": 4, "gpu_numbers": "0",
                          "grad_ckpt": False, "lora_rank": 32})
    data["model"]["version"] = VERSION
    data["data"]["exp_dir"] = data["s2_ckpt_dir"] = exp
    data["save_weight_dir"] = f"SoVITS_weights_{VERSION}"
    data["name"] = EXP
    data["version"] = VERSION
    os.makedirs(os.path.join(GSV, "TEMP"), exist_ok=True)
    cfg = os.path.join(GSV, "TEMP", "tmp_s2.json")
    with open(cfg, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.makedirs(os.path.join(GSV, data["save_weight_dir"]), exist_ok=True)
    _run("GPT_SoVITS/s2_train.py", "train-sovits.log", args=["--config", cfg])


def train_gpt(epochs=15, batch=4):
    exp = os.path.join(GSV, "logs", EXP)
    os.makedirs(os.path.join(exp, "logs_s1"), exist_ok=True)
    os.makedirs(os.path.join(GSV, f"GPT_weights_{VERSION}"), exist_ok=True)
    code = f"""
import yaml
d=yaml.load(open('GPT_SoVITS/configs/s1longer-v2.yaml'),Loader=yaml.FullLoader)
d['train'].update(precision='32',batch_size={batch},epochs={epochs},save_every_n_epoch=5,if_save_every_weights=True,
  if_save_latest=True,if_dpo=False,half_weights_save_dir='GPT_weights_{VERSION}',exp_name='{EXP}')
d['pretrained_s1']='{PRE}/s1v3.ckpt'
d['train_semantic_path']='{exp}/6-name2semantic.tsv'
d['train_phoneme_path']='{exp}/2-name2text.txt'
d['output_dir']='{exp}/logs_s1_{VERSION}'
import os;os.makedirs('TEMP',exist_ok=True)
yaml.dump(d,open('TEMP/tmp_s1.yaml','w'),default_flow_style=False)
"""
    subprocess.run([GSV_PY, "-c", code], cwd=GSV, check=True)
    _run("GPT_SoVITS/s1_train.py", "train-gpt.log", hz="25hz", args=["--config_file", "TEMP/tmp_s1.yaml"])


def status():
    try:
        with open(os.path.join(TRAIN, "list.txt"), encoding="utf-8") as f:
            n = sum(1 for _ in f)
    except OSError:
        n = 0
    total = 0.0
    if os.path.isdir(WAVS):
        for fn in os.listdir(WAVS):
            with wave.open(os.path.join(WAVS, fn), "rb") as w:
                total += w.getnframes() / w.getframerate()
    return {"pieces": n, "minutes": round(total / 60, 1)}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "add" and len(sys.argv) > 2:
        print(add(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None))
    elif cmd == "prepare":
        prepare()
        print("prepared")
    elif cmd == "train":
        train_sovits()
        train_gpt()
        print("trained")
    elif cmd == "dataset":
        n, total = dataset()
        print(f"{n} pieces, {total / 60:.1f} min")
    else:
        print(json.dumps(status()))
