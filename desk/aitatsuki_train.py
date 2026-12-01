"""AI Tatsuki, voice training: teach a voice model Tatsuki's own voice from many minutes of him speaking.

OmniVoice (desk/aitatsuki.py) copies one ~15 s clip. For a closer voice, GPT-SoVITS is fine-tuned on 10-30 minutes of
his speech (MIT licence, Japanese and English). Everything stays on this Mac, under desk/data/aitatsuki/train/:

  raw/<name>.wav     32 kHz mono sound of a video or recording of his own, raw/<name>.json whisper's timed words
  wavs/<name>-NNN.wav  the cut pieces, 3-10 s each
  list.txt           one line per piece: wav|tatsuki|ja|words  (the GPT-SoVITS list format)

  python3 desk/aitatsuki_train.py add <video or audio file>   take the sound out and write it down with whisper
  python3 desk/aitatsuki_train.py dataset                      cut every raw file into pieces and write list.txt
  python3 desk/aitatsuki_train.py status                       minutes gathered
  python3 desk/aitatsuki_train.py harvest                      his own voice from Transcribe recordings (see harvest())
  python3 desk/aitatsuki_train.py train-gpt                    teach the GPT part again on list_all.txt (videos + recordings)
  python3 desk/aitatsuki_train.py train-max [epochs=10]        overnight: train again, compare every copy, keep the best
  python3 desk/aitatsuki_train.py pick <a.ckpt> <b.ckpt> ...    compare GPT weights on the same test sentences

Recordings (2026-12-01, Tatsuki's request): Transcribe keeps meetings at 16 kHz with other people's voices too. Every
3-10 s line whisper wrote is cut out and scored against his voice in the videos (speaker vectors, gsv_voicematch.py);
only pieces that clearly sound like him are kept (rec-*.wav, list_all.txt). Because 16 kHz lacks the high sounds,
only the GPT part (rhythm, intonation, how he talks) learns from them; the SoVITS part (the sound of the voice) stays
trained on the clean videos, and list.txt (the reference clip) stays videos only.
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


SESSIONS = os.path.join(HERE, "data", "transcribe", "sessions")
CAND = os.path.join(TRAIN, "cand")
NOISE = re.compile(r"ご視聴|チャンネル登録|字幕|(.)\1{5,}|ありがとうございました。?$")


def _cand_pieces(segs):
    """Transcribe's lines {start, end, text} -> pieces of 3-10 s (same rule as pieces())."""
    out, cur = [], None
    for x in segs:
        text = " ".join(str(x.get("text") or "").split())
        a, b = float(x.get("start") or 0), float(x.get("end") or 0)
        if not text or NOISE.search(text) or b - a > MAX_S or b <= a:
            cur = _flush(cur, out)
            continue
        if cur and a - cur[1] < 0.6 and b - cur[0] <= MAX_S:
            cur = (cur[0], b, cur[2] + " " + text)
        else:
            cur = _flush(cur, out)
            cur = (a, b, text)
    _flush(cur, out)
    return out


def harvest(threshold=None):
    """Cut every recording into candidate pieces, score them against his voice, keep the ones that are him."""
    import glob
    import shutil
    shutil.rmtree(CAND, ignore_errors=True)
    os.makedirs(CAND, mode=0o700)
    texts = {}
    for sdir in sorted(glob.glob(os.path.join(SESSIONS, "*"))):
        sid = os.path.basename(sdir)
        pcm = os.path.join(sdir, "audio.pcm")
        if not os.path.exists(pcm) or os.path.getsize(pcm) < 16000 * 2 * 30:
            continue
        segs = []
        for cf in sorted(glob.glob(os.path.join(sdir, "chunks", "*.json"))):
            try:
                with open(cf, encoding="utf-8") as f:
                    segs += json.load(f)
            except (OSError, ValueError):
                pass
        with open(pcm, "rb") as f:
            raw = f.read()
        for i, (a, b, text) in enumerate(_cand_pieces(sorted(segs, key=lambda x: x.get("start") or 0))):
            a, b = max(0.0, a - 0.05), b + 0.1
            chunk = raw[int(a * 16000) * 2:int(b * 16000) * 2]
            if len(chunk) < 16000 * 2 * MIN_S:
                continue
            name = f"rec-{sid[:8]}-{i:04d}.wav"
            with wave.open(os.path.join(CAND, name), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(chunk)
            texts[name] = text
    with open(os.path.join(TRAIN, "cand.json"), "w", encoding="utf-8") as f:
        json.dump(texts, f, ensure_ascii=False)
    return rescore(threshold, again=False)


def _meeting_ids():
    """Recordings made in Meeting mode: there the microphone track is him and the others are on their own track."""
    import glob
    out = set()
    for m in glob.glob(os.path.join(SESSIONS, "*", "meta.json")):
        try:
            with open(m, encoding="utf-8") as f:
                if json.load(f).get("mode") == "meeting":
                    out.add(os.path.basename(os.path.dirname(m))[:8])
        except (OSError, ValueError):
            pass
    return out


def _match(ref_names, again):
    lst = os.path.join(TRAIN, "cand-ref.txt")
    with open(lst, "w") as f:
        f.write("\n".join(ref_names) + "\n")
    out = os.path.join(TRAIN, "cand-scores.json")
    args = [GSV_PY, os.path.join(HERE, "omnivoice", "gsv_voicematch.py"), CAND, out, lst] + (["--again"] if again else [])
    subprocess.run(args, check=True, cwd=os.path.join(HERE, "omnivoice"))
    with open(out) as f:
        return json.load(f)["scores"]


def rescore(threshold=None, again=True):
    """Two passes: first all pieces of his meeting microphone are the reference, then only the 60% most alike of them
    (some of their lines are the other people coming out of his speakers)."""
    meet = sorted(n for n in os.listdir(CAND) if n[4:12] in _meeting_ids())
    if len(meet) < 30:
        raise SystemExit("Not enough Meeting-mode recordings to learn how he sounds on the microphone")
    first = _match(meet, again)
    best = sorted(meet, key=lambda n: -first.get(n, 0))[:int(len(meet) * 0.6)]
    _match(best, True)
    return select(threshold)


def _who(diar, a, b):
    """The speaker heard for at least 85% of a..b in a split recording, or None."""
    got = {}
    for s, e, spk in diar:
        o = min(b, e) - max(a, s)
        if o > 0:
            got[spk] = got.get(spk, 0) + o
    if not got:
        return None
    spk, t = max(got.items(), key=lambda x: x[1])
    return spk if t >= 0.85 * (b - a) else None


def room_picks():
    """His pieces in recordings made in a room (In person). There his voice sounds too unlike his meeting microphone for
    one threshold, but each such recording is already split into speakers: in each one, the speaker whose pieces are on
    average closest to his voice is him, if clearly closer than the others. His pieces in the lower quarter of that
    speaker are left out (where the split went wrong). Written to room-picks.json."""
    import glob
    try:
        with open(os.path.join(TRAIN, "cand-scores.json")) as f:
            scores = json.load(f)["scores"]
    except (OSError, ValueError):
        return []
    picks, report = [], []
    for sdir in sorted(glob.glob(os.path.join(SESSIONS, "*"))):
        sid = os.path.basename(sdir)[:8]
        try:
            with open(os.path.join(sdir, "diar.json")) as f:
                diar = json.load(f)
        except (OSError, ValueError):
            continue
        segs = []
        for cf in sorted(glob.glob(os.path.join(sdir, "chunks", "*.json"))):
            try:
                with open(cf, encoding="utf-8") as f:
                    segs += json.load(f)
            except (OSError, ValueError):
                pass
        by = {}
        for i, (a, b, _t) in enumerate(_cand_pieces(sorted(segs, key=lambda x: x.get("start") or 0))):
            name = f"rec-{sid}-{i:04d}.wav"
            spk = _who(diar, a, b)
            if name in scores and spk:
                by.setdefault(spk, []).append((scores[name], name))
        means = sorted(((sum(v for v, _ in xs) / len(xs), spk) for spk, xs in by.items() if len(xs) >= 10), reverse=True)
        if len(means) < 2 or means[0][0] - means[1][0] < 0.08:
            report.append({"rec": sid, "him": None, "means": [round(m, 3) for m, _ in means]})
            continue
        mine = sorted(by[means[0][1]])
        keep = [n for _v, n in mine[len(mine) // 4:]]
        picks += keep
        report.append({"rec": sid, "him": means[0][1], "means": [round(m, 3) for m, _ in means], "kept": len(keep)})
    with open(os.path.join(TRAIN, "room-picks.json"), "w") as f:
        json.dump({"picks": picks, "report": report}, f)
    return picks


def select(threshold=None):
    """Keep pieces at least as close to his voice as the threshold (default: just under his own videos' lower range)."""
    with open(os.path.join(TRAIN, "cand-scores.json")) as f:
        res = json.load(f)
    with open(os.path.join(TRAIN, "cand.json"), encoding="utf-8") as f:
        texts = json.load(f)
    ref = res["reference"]
    th = threshold if threshold is not None else round(ref[len(ref) // 4], 3)  # as close as the lower quarter of his own mic pieces
    # Japanese only: the list says ja, and English words read as Japanese would teach it wrong sounds
    rooms = set(room_picks())
    keep = sorted(n for n, v in res["scores"].items()
                  if (v >= th or n in rooms) and not re.search(r"[A-Za-z]{2,}", texts.get(n, "")))
    for fn in os.listdir(WAVS):
        if fn.startswith("rec-"):
            os.remove(os.path.join(WAVS, fn))
    lines, total = [], 0.0
    for n in keep:
        dst = os.path.join(WAVS, n)
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{RATE}", "-c", "1", os.path.join(CAND, n), dst], check=True)
        with wave.open(dst, "rb") as w:
            total += w.getnframes() / w.getframerate()
        lines.append(f"{dst}|tatsuki|ja|{texts[n]}")
    with open(os.path.join(TRAIN, "list.txt"), encoding="utf-8") as f:
        base = [x for x in f.read().splitlines() if x.strip()]
    with open(os.path.join(TRAIN, "list_all.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(base + lines) + "\n")
    return {"threshold": th, "candidates": len(res["scores"]), "kept": len(keep), "minutes": round(total / 60, 1)}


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


def prepare(listfile="list.txt"):
    """GPT-SoVITS steps 1a-1c: phonemes, HuBERT features and 32 kHz copies, speaker vector, semantic tokens."""
    opt = os.path.join(GSV, "logs", EXP)
    os.makedirs(opt, exist_ok=True)
    common = {"inp_text": os.path.join(TRAIN, listfile), "inp_wav_dir": "", "exp_name": EXP, "opt_dir": opt,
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


def train_gpt(epochs=15, batch=4, start=None, every=5):
    exp = os.path.join(GSV, "logs", EXP)
    os.makedirs(os.path.join(exp, "logs_s1"), exist_ok=True)
    os.makedirs(os.path.join(GSV, f"GPT_weights_{VERSION}"), exist_ok=True)
    code = f"""
import yaml
d=yaml.load(open('GPT_SoVITS/configs/s1longer-v2.yaml'),Loader=yaml.FullLoader)
d['train'].update(precision='32',batch_size={batch},epochs={epochs},save_every_n_epoch={every},if_save_every_weights=True,
  if_save_latest=True,if_dpo=False,half_weights_save_dir='GPT_weights_{VERSION}',exp_name='{EXP}')
d['pretrained_s1']='{start or PRE + "/s1v3.ckpt"}'
d['train_semantic_path']='{exp}/6-name2semantic.tsv'
d['train_phoneme_path']='{exp}/2-name2text.txt'
d['output_dir']='{exp}/logs_s1_{VERSION}'
import os;os.makedirs('TEMP',exist_ok=True)
yaml.dump(d,open('TEMP/tmp_s1.yaml','w'),default_flow_style=False)
"""
    subprocess.run([GSV_PY, "-c", code], cwd=GSV, check=True)
    _run("GPT_SoVITS/s1_train.py", "train-gpt.log", hz="25hz", args=["--config_file", "TEMP/tmp_s1.yaml"])


TEST_SENTENCES = [
    "今日はさ、朝からずっと画面に向かってて、気づいたらもう夕方だったんだよね。",
    "でもまあ、ひとつ前に進んだのは事実だから、そこはちゃんと認めていいと思う。",
    "お金のことって、考え出すと止まらないけど、数字を見ると意外と落ち着くんだよ。",
    "で、明日はどうするかっていうと、まず最初の五分だけやるって決めておく。",
    "正直ちょっと疲れてるけど、それも含めて今日の自分って感じかな。",
    "人に何かを渡せた日って、なんか気持ちが軽くなるよね。",
    "じゃあ最後にひとつだけ聞くね。今日いちばん大事だったことって何だった？",
    "よし、今日はここまで。ゆっくり休んで、また明日話そう。",
]


def pick(weights):
    """Say TEST_SENTENCES with each GPT weight file, let whisper listen, and return them best first:
    [(mean closeness to the words, worst sentence, path)]. Whisper measures how clearly the words come out (a
    weight that mumbles, skips or repeats scores low); it cannot judge how natural it sounds."""
    import shutil
    import tempfile
    import aitatsuki_daily as ad
    out = tempfile.mkdtemp(prefix="gsvpick-", dir=TRAIN)
    sf = os.path.join(out, "sentences.json")
    with open(sf, "w", encoding="utf-8") as f:
        json.dump(TEST_SENTENCES, f, ensure_ascii=False)
    with open(os.path.join(TRAIN, "pick.log"), "ab") as f:
        subprocess.run([GSV_PY, os.path.join(HERE, "omnivoice", "gsv_compare.py"), out, sf] + list(weights),
                       cwd=os.path.join(HERE, "omnivoice"), stdout=f, stderr=subprocess.STDOUT, check=True)
    res = []
    for w in weights:
        d = os.path.join(out, os.path.splitext(os.path.basename(w))[0] + "-" + os.path.basename(os.path.dirname(w)))
        got = []
        for i, s in enumerate(TEST_SENTENCES):
            with wave.open(os.path.join(d, f"{i:02d}.wav"), "rb") as r:
                pcm = r.readframes(r.getnframes())
            got.append(ad.heard_ok(s, ad._wav16(pcm)))
        res.append((round(sum(got) / len(got), 4), round(min(got), 4), w))
    shutil.rmtree(out, ignore_errors=True)
    return sorted(res, key=lambda x: (-x[0], -x[1]))


def train_max(epochs=10):
    """As much as the data allows, overnight: the GPT part again from the one trained on the videos, on every piece of
    his voice (list_all.txt), keeping a copy every 2 epochs. Then every copy and the voice in use now are compared on
    the same sentences, and only the best stays in use (the rest move to GPT_weights_<v>-runs/<time>/)."""
    import glob
    import shutil
    import time as _t
    stamp = _t.strftime("%Y%m%d-%H%M%S")
    wd = os.path.join(GSV, f"GPT_weights_{VERSION}")
    keep = os.path.join(GSV, f"GPT_weights_{VERSION}-runs", stamp)
    os.makedirs(os.path.join(keep, "before"), exist_ok=True)
    os.makedirs(os.path.join(keep, "new"), exist_ok=True)
    for f in glob.glob(os.path.join(wd, EXP + "*.ckpt")):  # the voice in use now: kept to compare and to go back to
        shutil.copy2(f, os.path.join(keep, "before"))
    start = os.path.join(GSV, f"GPT_weights_{VERSION}-videos-only", EXP + "-e15.ckpt")
    prepare("list_all.txt")  # only new pieces are worked out again; the rest is reused
    s1 = os.path.join(GSV, "logs", EXP, f"logs_s1_{VERSION}")
    if os.path.isdir(s1):
        shutil.move(s1, s1 + "-" + stamp)
    began = _t.time()
    train_gpt(epochs=epochs, start=start if os.path.exists(start) else None, every=2)
    new = [f for f in glob.glob(os.path.join(wd, EXP + "*.ckpt")) if os.path.getmtime(f) >= began]
    for f in new:
        shutil.move(f, os.path.join(keep, "new", os.path.basename(f)))
    for f in glob.glob(os.path.join(wd, EXP + "*.ckpt")):
        os.remove(f)  # the copies in before/ stay
    cands = glob.glob(os.path.join(keep, "new", "*.ckpt")) + glob.glob(os.path.join(keep, "before", "*.ckpt"))
    ranked = pick(cands)
    best = ranked[0][2]
    shutil.copy2(best, os.path.join(wd, os.path.basename(best)))
    report = {"at": stamp, "ranked": [{"score": s, "worst": w, "file": os.path.relpath(p, GSV)} for s, w, p in ranked],
              "inUse": os.path.relpath(best, GSV)}
    with open(os.path.join(TRAIN, "train-max.json"), "w") as f:
        json.dump(report, f, indent=1)
    subprocess.run(["pkill", "-f", "speak_gsv.py"])  # it loads the new weights the next time it is asked
    return report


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
    elif cmd == "harvest":
        print(json.dumps(harvest(float(sys.argv[2]) if len(sys.argv) > 2 else None)))
    elif cmd == "rescore":
        print(json.dumps(rescore(float(sys.argv[2]) if len(sys.argv) > 2 else None, again=True)))
    elif cmd == "select":
        print(json.dumps(select(float(sys.argv[2]) if len(sys.argv) > 2 else None)))
    elif cmd == "train-gpt":
        # the GPT part again on videos + recordings, going on from the GPT trained on the videos. Its old files stay in
        # place while it trains (the voice keeps working) and move aside once the new ones are there.
        import shutil
        import time as _t
        wd = os.path.join(GSV, f"GPT_weights_{VERSION}")
        old = os.path.join(GSV, f"GPT_weights_{VERSION}-videos-only")
        began = _t.time()
        prev = [os.path.join(wd, f) for f in os.listdir(wd) if f.startswith(EXP)]
        best = max(prev, key=lambda f: int(re.search(r"-e(\d+)", f).group(1))) if prev else None
        os.makedirs(old, exist_ok=True)
        start = shutil.copy(best, os.path.join(old, os.path.basename(best))) if best else None
        sem = os.path.join(GSV, "logs", EXP, "6-name2semantic.tsv")
        if not os.path.exists(sem) or os.path.getmtime(sem) < os.path.getmtime(os.path.join(TRAIN, "list_all.txt")):
            prepare("list_all.txt")  # about 1.5 hours for 75 minutes of sound on an M1
        # Lightning would go on from the last run's own checkpoint (and refuse it): that run's folder moves aside
        s1 = os.path.join(GSV, "logs", EXP, f"logs_s1_{VERSION}")
        if os.path.isdir(s1):
            shutil.move(s1, s1 + "-" + _t.strftime("%Y%m%d-%H%M%S"))
        train_gpt(epochs=int(sys.argv[2]) if len(sys.argv) > 2 else 4, start=start, every=2)
        for f in prev:
            if os.path.exists(f) and os.path.getmtime(f) < began:
                shutil.move(f, os.path.join(old, os.path.basename(f)))
        print("trained")
    elif cmd == "train-max":
        print(json.dumps(train_max(int(sys.argv[2]) if len(sys.argv) > 2 else 10)))
    elif cmd == "pick" and len(sys.argv) > 2:
        print(json.dumps(pick(sys.argv[2:])))
    elif cmd == "dataset":
        n, total = dataset()
        print(f"{n} pieces, {total / 60:.1f} min")
    else:
        print(json.dumps(status()))
