# 2027-01-02 Secretary：カレンダーで足した予定が消える

## ひとこと
- いま：直しは main に。Mac 側は自動で届く
- 次：Worker を公開（スマホの画面はこれで直る）
- 待ち：本人の公開の OK

## 原因（手元で再現）
- 場所なしの予定を足すと To do 扱いになり、畳まれた行に入って表に出なかった。
- Mac が起きた直後、追加を読む前に作った1日を送り、画面がそれを正しいとみなして予定を隠した。
- Google に書くのは Mac だけ。Mac が寝ていても「Google Calendar gets it too」と出していた。
- Google に届かないとき、Mac はその追加を捨てていた。

## 直し
- 足した予定は選んだ時刻に出る（Mac が `evedits.json` の `own` に覚える）。
- `GET /api/cal` の `acts` に `wait`（まだ outbox にある）。Mac が受け取るまで画面に残す。
- 届かない変更は `evedits.json` の `retry` に置き、1分ごとに2日まで。Google の id を固定し、二重に入らない。
- 文面を Mac が起きているかで変え、待っている件数を出す。

## 残り
- 公開：`cd secretary && npx wrangler deploy`（表の変更なし）。本物の Google への追加は未確認。
