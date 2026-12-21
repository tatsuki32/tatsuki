# Scrapbox → Rhizome Box の取り込み口

## ひとこと
- いま：9つ全部（2,247ページ）移した
- 次：確認が済んだら IMPORT_KEY を消す
- 待ち：保留の画像3つを公開するか

## やったこと
- Worker に `/_/api/desk/import`（titles・import・undo）。鍵は IMPORT_KEY。今あるページは変えない、undo は rev 1 だけ。
- `desk/scrapbox_import.py`：fetch・plan・run・undo。題の重なりは ORDER で決まるので、どの順に流しても同じ結果。
- gknd：5ページ中1ページを公開で作成（空2・settings・初期の Get started を除外）。

## 次の一手
- 公開6つは `fetch` で取れる。非公開3つは Scrapbox の Export Pages の JSON を `desk/data/rhizomebox/scrapbox/` に置く。
- 全部の書き出しがそろってから `plan` で重なりを見て、tatsuki3284 から順に `run`。

## 2026-12-21 続き
- 公開6つを `fetch`（途中で切れたので取り直しの処理を足した）→ `run`。tatsuki3284 1,402・rutatsuki 215・jptatsuki 28・kokosei-inc 16・entatsuki 5・gknd 1。改名14件。
- 題にタブ文字がある1件は空白に直して入れた。
- 非公開は Chrome（本人のログイン）で読み、JSON で保存。Chrome は同じサイトから2つ目のダウンロードを止めるので、本人の許可が要る。
- language-labo-tatsuki は書き出し済みだが、ORDER で後ろなので tatsuki3284me・brainforfun のあとに入れる。
- 非公開3つ：tatsuki3284me 217・brainforfun 357・language-labo-tatsuki 6、非公開で。改名21件。訪問者からは 404 を確認。
- Chrome の2つ目以降のダウンロードは、新しいタブで1つにまとめて保存すると通った。

## 画像とファイル
- 406個中401個を移した。2個は Scrapbox で消えている。3個は Scrapbox で非公開なのに公開ページにあるので保留（送ってあるがリンクは元のまま）。
- 非公開プロジェクトの画像は Chrome で `fetch(..., {credentials: 'same-origin'})`（include だと転送先の CORS で落ちる）、zip にして1タブ1回保存。
- 取り込み口は送る前の位置情報消しを通らない。公開ページの写真8枚に GPS があったので消した。今は送る前に必ず中身を調べる（`prepare`）。後から全部見直し、残りなし（`audit`）。
- Scrapbox は [名前 URL]、Rhizome Box のファイルは [/files/x 名前]。relink で直す。
