# 2026-12-25 Today recap（Idea Ears の daily-wrap-up）

## ひとこと
- いま：今日の振り返りカードを作った
- 次：本人が Home で使ってみる
- 待ち：なし

## やったこと
- Home に Today recap カード（Done の数・作業時間・残り上位5件・明日に回す）。20:30 以降は Today の上。
- `#recap`：1日の一覧、‹ › と週のチップ。
- `desk/day_recap.py`：20:30〜21:30 に1日1回、音なしの通知。`/api/dayrecap`。
- 明日に回すは planDate だけ。期日を動かすと Reflections の「期日を動かした」が出るので触らない。

## メモ
- headless Chrome の 375px 確認は DevTools の Emulation（mobile:false）で。mobile:true だと meta viewport がなく 980px になる。
