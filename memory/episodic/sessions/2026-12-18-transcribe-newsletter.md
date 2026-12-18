# 2026-12-18 Transcribe にメルマガのモード

## ひとこと
- いま：録音でメルマガを書く仕組みができた
- 次：レッスン後に録音の画面を再起動
- 待ち：本人が1号目を話して録る

## やったこと
- `desk/transcribe/newsletter.py`：今週の素材（体の数字・Study Focus・英会話レポート・コミット・ブログ・お便り）と Claude の案（件名・冒頭・本題の候補）、録音から号の下書き、決まった締め、Campus Letter の下書きへ。
- `server.py` に purpose `letter`、`/api/letter/brief`、`/api/sessions/<id>/letter`。画面に Newsletter モードと素材の欄と号の編集欄。
- Minutes から外し、Desk の Transcribe 一覧に「Letter ·」。
- 試験 `desk/tests/test_transcribe_letter.py`。

## 注意
- 8791 は英会話のレッスンを録音中だったので再起動していない。変更は 8791 の再起動から効く（録音が終わってから）。
- blog の試験と同じプロセスで回すと DESK_BLOG_DIR がぶつかるので別々に回す。
