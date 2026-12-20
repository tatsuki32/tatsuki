# Scrapbox → Rhizome Box の取り込み口

## ひとこと
- いま：gknd の1ページを移した
- 次：本人が見て OK なら残り8つ
- 待ち：非公開3つの書き出しファイル

## やったこと
- Worker に `/_/api/desk/import`（titles・import・undo）。鍵は IMPORT_KEY。今あるページは変えない、undo は rev 1 だけ。
- `desk/scrapbox_import.py`：fetch・plan・run・undo。題の重なりは ORDER で決まるので、どの順に流しても同じ結果。
- gknd：5ページ中1ページを公開で作成（空2・settings・初期の Get started を除外）。

## 次の一手
- 公開6つは `fetch` で取れる。非公開3つは Scrapbox の Export Pages の JSON を `desk/data/rhizomebox/scrapbox/` に置く。
- 全部の書き出しがそろってから `plan` で重なりを見て、tatsuki3284 から順に `run`。
