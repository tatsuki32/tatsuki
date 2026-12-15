# 議事録が自動でできない（Transcribe の途中切れ）

## ひとこと
- いま：途中で切れた録音も自動で議事録に
- 次：使ってみて確かめる
- 待ち：なし

## 原因
- 録音の画面が閉じる・Mac が眠る・再起動すると、状態は「Stopped early」のまま。「Transcribe what was saved」を押すまで文字にならず、Minutes は文字になった録音（done・partial）しか見ない。

## 直したこと
- `desk/transcribe/server.py` の `finish_stale`：起きている時間（monotonic）で10分音が来なければ自動で文字起こしへ。スリープ明けに画面が続きを送れるよう待つ。自動録音は `auto.py` の担当なので触らない。6時間を超えるものは始めない。
- 試験：`python3 -m unittest desk.tests.test_transcribe`
- 反映には 8791 の立ち上げ直しが要る（`pull.sh` は再起動しない）。

## もう1つの原因（同じ日）
- 要約を頼んだときネットが切れていると、1分おきに3回失敗してあきらめていた。`desk/minutes.py` でネット切れと混雑は回数に入れず、5分おきに頼み直す。失敗の種類はログに出す（前は何も出なかった）。
