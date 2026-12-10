# 2026-12-10 Reader：ページの完了ボタンと Drive の音声トラック

## ひとこと
- いま：本の完了%と音声を足した
- 次：本物の教科書で音声を選ぶ
- 待ち：Desk の再起動（自動）

## やったこと
- `reader.py`：本に `done`（完了したページ番号。ページのない本は章）。`meta` に `done`・`doneUnit`・`doneTotal`・`donePct` と `audio`。`PUT /api/reader/books/<id>/done {n, done}`。
- `reader_audio.py`（新規）：Drive の音声のあるフォルダを探して本の題に合う順に出す（`find`。日本語の題はカタカナの言語名を英語に置き換えて比べる `ALIAS`）、選んだフォルダの音声を番号順にして本の `audio` に（`attach`）、最初の再生で Drive から取って `data/reader/audio/<本>/` に置き、裏で残りも取る（`prefetch`）、続きの番号・自動で次へ・速さ（`settings`）。Drive は読むだけ（`reader_drive` の接続）。`reader_drive._get` に `limit`（1本 300MB まで）。
- `index.html`：Pages の帯に「Mark page done」（D キー）、右の欄の上に完了の棒と「N / M pages done · %」、本の一覧のカードにも。ページのない本は「Mark chapter done」。右の欄に Audio タブ（フォルダ探し・番号つきの一覧・Prev/Play/Next・速さ・位置・自動で次へ）。再生は画面の描き直しで止まらないよう `RDA` の Audio 1つ。本を離れると止まる。
- 試験：`desk/tests/test_reader_audio.py`、偽の Drive に音声フォルダを足した（`parents: media` なので My Drive の一覧の試験は変わらない）。`desk-readerdrive-test` の画面で完了・探す・Use・一覧まで確認。

## 決めたこと
- 完了の%は「押したページ ÷ 全ページ」。前の「開いたページ」の%は残す（本の一覧は完了があればそちらを出す）。
- 音声と課（ページ）を自動でつなぐのは次の段。

## 次の一手
- 本物の New Express で Audio → Find audio in Drive → 「Esperanto_NewExpress_Audio」（78本）を Use。
