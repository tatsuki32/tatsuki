# 2026-12-15 Calendar の予定に Start now / Later

## ひとこと
- いま：予定を今から始める・ずらせる
- 次：本物の Desk で使ってみる
- 待ち：なし

## やったこと
- `desk/index.html`：今日の予定の行に Start now（`evStart`、timelog に `calEventId`）と Later（`evLater`、`evmoves` に Desk だけの移動）。止めて完了で予定の Done。
- `desk/server.py`：COLLECTIONS に `evmoves`。`desk/menubar.py`：移動をメニューバーにも反映。
- 試験は desk-study-test（4787）にカレンダーの写しを入れて、ずらす・始める・止めて完了を確認。

## 決めたこと
- Google カレンダーは書き換えない（Desk の表示だけ動かす）。
