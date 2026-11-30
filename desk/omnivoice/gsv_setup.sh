#!/bin/bash
# AI Tatsuki voice training: install GPT-SoVITS (MIT) into desk/omnivoice/engine/gptsovits without conda.
# Uses the Python 3.11 that OmniVoice's setup already put in engine/python. Pretrained models come from the project's
# own Hugging Face repo (the same files its install.sh fetches). Safe to run again: finished steps are skipped.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
E="$HERE/engine"
G="$E/gptsovits"
PY="$E/python/cpython-3.11.18-macos-aarch64-none/bin/python3.11"
# pinned: the code commit and the model repo revision used on 2026-12-01 (newer ones are not taken without a look)
GSV_COMMIT=6d51ffceafbf240145619af4c92408a6e54b7924
HF_REV=0c47645e02a7bc3688d7b263b0042c81e3cd82cd
HF="https://huggingface.co/XXXXRT/GPT-SoVITS-Pretrained/resolve/$HF_REV"

if [ ! -d "$G" ]; then
  git clone https://github.com/RVC-Boss/GPT-SoVITS.git "$G"
  git -C "$G" checkout -q "$GSV_COMMIT"
fi
[ "$(git -C "$G" rev-parse HEAD)" = "$GSV_COMMIT" ] || { echo "GPT-SoVITS is not at the pinned commit $GSV_COMMIT"; exit 1; }
[ -x "$E/gsv/bin/python" ] || "$PY" -m venv "$E/gsv"
P="$E/gsv/bin/python"
"$P" -m pip install -q --upgrade pip wheel setuptools
"$P" -m pip install -q "torch==2.7.1" "torchaudio==2.7.1"  # newer torchaudio needs TorchCodec + FFmpeg libraries
# the list without packages only needed for Chinese/Korean/Cantonese text, ASR tools or source builds that fail on macOS
grep -v -E '^(--no-binary|g2pk2|ko_pron|ToJyutping|python_mecab_ko|opencc|funasr|modelscope|ctranslate2|onnxruntime-gpu)' "$G/requirements.txt" > "$E/gsv-req.txt"
"$P" -m pip install -q -r "$E/gsv-req.txt" "torch==2.7.1" "torchaudio==2.7.1"
"$P" -m pip install -q jieba jieba_fast resampy opencc-python-reimplemented imageio-ffmpeg
ln -sf "$("$P" -c 'import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())')" "$E/gsv/bin/ffmpeg"

cd "$G"
if [ ! -d GPT_SoVITS/pretrained_models/sv ]; then
  curl -fL --retry 5 -o pretrained_models.zip "$HF/pretrained_models.zip"
  unzip -q -o pretrained_models.zip -d GPT_SoVITS && rm pretrained_models.zip
fi
if [ ! -d GPT_SoVITS/text/G2PWModel ]; then
  curl -fL --retry 5 -o G2PWModel.zip "$HF/G2PWModel.zip"
  unzip -q -o G2PWModel.zip -d GPT_SoVITS/text && rm G2PWModel.zip
fi
PREFIX="$("$P" -c 'import sys;print(sys.prefix)')"
if [ ! -d "$PREFIX/nltk_data" ]; then
  curl -fL --retry 5 -o nltk_data.zip "$HF/nltk_data.zip"
  unzip -q -o nltk_data.zip -d "$PREFIX" && rm nltk_data.zip
fi
JT="$("$P" -c 'import os,pyopenjtalk;print(os.path.dirname(pyopenjtalk.__file__))')"
if [ ! -d "$JT/open_jtalk_dic_utf_8-1.11" ]; then
  curl -fL --retry 5 -o jtalk.tar.gz "$HF/open_jtalk_dic_utf_8-1.11.tar.gz"
  tar -xzf jtalk.tar.gz -C "$JT" && rm jtalk.tar.gz
fi
echo "GPT-SoVITS ready"
