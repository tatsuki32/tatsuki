# 2026-12-24 Voice Type（どのアプリでも F5 で音声入力）

## ひとこと
- いま：F5 で話すと文字が入る道具を作った
- 次：本人が許可を押して F5 を試す
- 待ち：マイクとアクセシビリティの許可

## やったこと
- Mac 標準の音声入力と比べて説明（標準は1言語ずつ・手で切り替え）。本人が自作を選んだ。キーは F5。
- whisper-cli は毎回の読み込みで約5秒 → whisper.cpp v1.9.5 の whisper-server を作って常駐（127.0.0.1:8771）。
- 自動判定（`language=auto`）は判定と書きで2回エンコードして約3.5秒。話している間に先頭を `detect_language` で送り、離したら言語を固定して書く形で約1.9秒に。
- `audio_ctx` を小さくすると large-v3-turbo は意味のない文を出す（384 で全滅）。使わない。
- verbose_json は言語の確率を出すために余計にエンコードする（`-nlp` で止める）。server は前の要求の値を残すので毎回全部送る。
- Mac の認識（SFSpeech）はこの Mac で ja・ru だけ端末内が使え、en・es は言語のダウンロードが要る。今回の途中表示には使っていない（次フェーズ）。
- `desk/app/voicetype.swift`（F5・Esc は CGEventTap、⌃⌥Space は Carbon、AVAudioEngine で16kHz、吹き出し、⌘V で入力して元のクリップボードを戻す）、`desk/voicetype-setup.sh`、`setup-mac.sh` に追加、`desk/tests/test_voicetype.py`。
- `--transcribe` で en・ja・ru の合成音声が全部正しく、離してから約1.9秒。

## 確かめていないこと
- 本物のマイクと F5 のキー（本人の許可と手が要る）。MacBook のマイクのキー（176）がアプリに届くか。スペイン語（この Mac に `say` のスペイン語の声がなかった）。
