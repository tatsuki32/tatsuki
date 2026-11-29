# 2026-11-29 Reader の Pages（PDF に書き込む）

## ひとこと
- いま：PDF に書き込める画面ができた
- 次：本物の教科書で使ってみる
- 待ち：本人が Mac で試す

## やったこと
- 要件定義（LemY8opvkPfeNUgoj7hx7N）を承認してもらって実装。PDF を元のページのまま開き、文字メモ・ハイライト・下線・取り消し線・線・矢印・四角・丸・付箋・しおり・選んで訳す・Pin to page・⌘Z・書き込み入り PDF の保存。
- `desk/app/pdfpages.swift`（info・render・words・export）、`desk/reader_pages.py`、`readmarks` に `pdf` の位置。
- 試験サーバー `desk-pages-test`（4771）で一通り確認。

## 分かったこと
- PDFKit の `characterBounds(at:)` はリガチャのあとで2文字ほど右にずれる。語の四角は `page.selection(for: range).bounds(for:)` で取る。
- Chrome 系の鏡写し PDF は、選択の四角も原点の反対側に出ることがある（中心が負なら反転）。
- Desk の `render()` は窓に戻ったときなど背景でも走る（`loadApiMemos`）。開いている入力が消えるので、Pages は描き直さない守りを入れた。
- `pg` の名前は「今日の進捗」が使っている。部品は `rpg`。
- サンドボックスでは `.claude/launch.json` が読み取り専用なので、`git stash` が途中で止まる。比較のために stash しない（一時フォルダに `git show HEAD:<file>` で写して試す）。

## 残り
- `test_reader` の声の一覧のテストは、この変更の前から落ちている（Mac にある声で結果が変わる）。
