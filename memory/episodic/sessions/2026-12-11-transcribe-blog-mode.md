# 2026-12-11 Transcribe の「ブログ用に録音」

## ひとこと
- いま：ブログ用の録音モードを入れた
- 次：本物の録音で1本書いて読む
- 待ち：本人が試して口調を見る

## やったこと
- 最初は予備のボイスレコーダー（Transcribe と別に録る）の要件を書いたが、本人の判断で作らないことに。同時録音は macOS では可能（マイクは共有、TatsukiMeetWatch・AudioTap を別プロセスで）と確かめた。
- 代わりに Transcribe に Blog モード：メモに写真と説明（notes.py）、議事録を作らず blogpost.py が Sonnet で Tany Blog の記事の下書き、プレビュー・版・管理画面の下書き・予約枠。
- 試験 `desk.tests.test_transcribe_blog`。sips はサンドボックスの中だと一時フォルダに書けず失敗する（本番では問題なし）。

## 次の一手
- 8791 の Transcribe サーバーを立ち上げ直す（pull.sh は再起動しない）。
- 本物の Claude で1本作り、口調と事実の足し方を本人が見る。
