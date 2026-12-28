# Translate の言語を Google 翻訳の全言語に（2026-12-28）

## ひとこと
- いま：約190言語を検索で選べる
- 次：Google の鍵を入れると Google が訳す
- 待ち：なし

## やったこと
- `desk/translate_langs.py`：Google の公式の一覧（NMT）をコードと英語名で。言語コードの形の確かめもここに一本化（`mni-Mtei` は8文字で前の正規表現に落ちていた）。
- `desk/index.html`：検索つきの選択窓 `xlPick`。日本語名とその言語の名前は `Intl.DisplayNames` から出す。From も選べる。
- `desk/anki.py`：デッキ名の言語名に同じ一覧を使う。

## 分かったこと
- Chrome の Google 翻訳は打っている途中の文も URL に残るので、History に途中の文が並んでいた。同じ日に `translate.unfinished` で外し、前の分は論理削除した。
- `test_anki` の `test_audio_is_aac` はサンドボックスの中では前から落ちる。
