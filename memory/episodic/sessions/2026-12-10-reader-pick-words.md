# 2026-12-10 Reader：囲んで読む・学ぶ言語・検索欄

## ひとこと
- いま：単語表を囲むと読める
- 次：本物の Desk で使ってもらう
- 待ち：なし

## やったこと
- `pdfpages ocrbox`（Swift）と `reader_pages.read_area`：囲んだ所だけ Vision で読む。日本語先とラテン文字先の2回を合わせ、単語表は語と意味を1行に（`pair_rows`）、本人のカードの綴りで字上符を直す。
- 本の `studyLang`・`studySuggest`（題は NFKC にしてから探す。macOS のファイル名はペが ヘ+゜ になっている）。
- `reader_search.py`：打った語から Haiku が候補を出す。
- 画面：Read area の道具、右の欄の学ぶ言語の1行と検索欄、行の一覧から調べる。

## 気づき
- ローカルでコミットしたときは `pull.sh` がサーバーを再起動しないので、`launchctl kickstart -k gui/$(id -u)/com.tatsuki.desk.server` が要る。
- `cards` のコレクションはリストのこともある（`load_locked` の戻りは dict とは限らない）。
