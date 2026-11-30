# 2026-11-30 Reader の右に Rhizome Box、スキャン PDF の OCR

## ひとこと
- いま：右の欄でメモ、OCR で語が押せる
- 次：Worker の公開と鍵の設定
- 待ち：本人の公開の許可

## やったこと
- OCR：`app/pdfpages.swift` に `ocr`（Vision、言語の補正なし）。`reader_pages.py` の `ocr` が日本語先と英語先の2回を合わせて字上符を残す（New Express の p.31 で「ĉu」「hieraŭ」「fianĉinon」を確認。1ページ約1.1〜1.5秒）。文字の層の語がつながっている PDF（New Express がそう）も OCR に回す（`bad_layer`）。
- Rhizome Box：埋め込みはログインの Cookie（SameSite=Lax）が枠に届かないのでやめ、Worker に Desk 用の入口 `/_/api/desk/note`（鍵 `NOTES_KEY`）。Desk は `reader_notes.py` が中継し、ページは `notation.js` で表示。行の編集・自動保存・ぶつかったときの読み直し・[言葉] の移動・Add to note を試験サーバーで確認。
- 同じ日に、エスペラントの OKR に「教科書を2周」（1周目は文法の偵察、表を写して音読、例文1〜2文をノートへ）を入れた（データだけ）。

## 次の一手
- 本人の許可のあと：`cd rhizomebox && npx wrangler deploy`、`bash desk/notes_setup.sh`。
