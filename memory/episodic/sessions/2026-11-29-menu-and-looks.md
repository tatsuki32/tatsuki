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

## 追記：Settings
- `#settings` を足し、見た目の切り替えを左下からここへ移した。Pinned の外し方、Home の2列のオンオフ、音、キーの一覧も。
- 表示の言語切り替え（Google 翻訳）と、コードと仕様の ZIP 書き出しは `tool-urge.md` に従い `memory/semantic/parked-tools.md` に置いた（12/6 に見る）。

## 追記：Morning を押すと固まる
- Desk の窓の中で `/routine/` に移動して固まっていた。窓の中ではサーバーの `POST /api/routine/open` が `open` で既定のブラウザに開く形にした。`main.swift` の `isDesk` からも `/routine` を外した（効くのは次のアプリのビルドから）。本物の Desk の窓ではまだ押していない。

## 追記：Today の習慣
- 習慣 Claude コマンドを外し、睡眠7.5時間・1万歩（記録から自動で✓）と Log spending（手で✓）を足した。Mac のデータは `once.py` の `2026-11-29-habits` が4747の起動時に1回で直す（過去の記録からも✓）。
- Today：Routines & habits を全部出す、見出しは「N done · nice start」、予定は開始–終了。

## 追記：Meeting check
- Should we meet? を「Does this need a meeting?」（メニューは Meeting check）にし、予定の前に文章を貼って考える形にした（intake・meettext、メールの印、Home の1行、Not doing の時間と円）。本物の Claude とメールの印は未確認。
- 同じフォルダで別のセッションが `desk/index.html` などを編集中だったので、自分の変更だけを HEAD に当て直して stage した（`git hash-object` と `update-index`）。
