# 2026-12-18 レッスンを英語以外にも

## ひとこと
- いま：レッスンが5言語に
- 次：本物の授業で試す
- 待ち：なし

## やったこと
- Transcribe の English lesson を Language lesson に。録音画面の「Learning」で English・Serbian・Russian・Vietnamese・Esperanto を選ぶ（meta `lesson_lang`）。
- `lesson.py` の `TARGETS`：言語ごとの基準・違いの欄・書き方の注意。英語以外は `REPORT_SYSTEM_ANY`・`VOICE_PROMPT_ANY` を使い、英語は前の文のまま。
- 文字起こしは英語のまま（授業はたいてい英語）。Claude は誤認識から元の語を推し、Gemini は音そのものを聞く。
- Google ドキュメントのフォルダと Anki のデッキが言語ごとに分かれる。
- 375px でモードのボタンが切れていたので、狭い画面では折り返すようにした。

## 次の一手
- 本物のセルビア語の授業で、英語の文字起こしからでも単語が拾えるか見る。足りなければ whisper の言語を選べるようにする。
