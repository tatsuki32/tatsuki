# 2026-11-29 メニューを短くし、見た目を3つに

## ひとこと
- いま：左のメニューを10行にした
- 次：Mac で A キーと色を試す
- 待ち：本人が使ってみた感想

## やったこと
- 案のページ（4案）を作り、本人が A＋B＋C の組み合わせを承認。
- `desk/index.html`：見た目 Paper・Warm・Night（`html[data-dtheme]`、`desk-theme`）。左は CORE_NAV＋Pinned＋Recent＋Projects＋All screens。All screens（`openAll`、A キー）は6つのまとまりの板で、Not tried yet・Rarely used・Hidden・Tools もここ。Home に「Pick up where you left off」「Try one today」。
- 試験サーバー（desk-study-test）で 1200px と 375px を確認。Desk のページには viewport の meta がないので、375px の確認は meta を一時的に足して行った。

## 決めたこと
- ピン留めは端末の localStorage（`usage.py` の pins は「動かさない」の意味なので別にした）。
- 左のメニューの行は絵文字をやめ、まとまりの色の四角にした。

## 次の一手
- 使ってみて、まとまりの分け方（`VG_OF`）と Try one today の出方を直す。
