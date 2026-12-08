# 2026-12-08 Post Stats（自分の投稿の数を毎晩集める）

## ひとこと
- いま：投稿の数とコメントを毎晩集めて Desk とメールに出す
- 次：明日の朝に本物の1回目を見る
- 待ち：Threads の数は許可が足りない

## やったこと
- `desk/poststats.py`：Instagram（全アカウント）・Threads・note・ブログ・短縮リンクを1晩1回（3:30 以降）。前の夜との差を出す。コメントは本文も、新しいものだけ。
- go.tany.im の Worker に `posts`・`stats`・`talk`（Instagram）と `/api/th/<id>/posts` を足して公開。
- `#poststats` の画面、Home の1行、「昨日の記録」メールの「投稿」欄。
- 試しの実行で約560投稿。note の下書きに戻した記事はコメントが 404 になるので、その記事だけ飛ばす。

## 気づいたこと
- 最初の夜は過去のコメントを全部「新しい」と数えてしまうので、覚えるだけにした（`seen.json`）。
- Threads は今の許可（threads_basic・content_publish）では insights が取れない。
