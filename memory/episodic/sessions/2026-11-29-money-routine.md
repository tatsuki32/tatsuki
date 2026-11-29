# 2026-11-29 お金の決まりごと

## ひとこと
- いま：お金の毎日の確認を入れた
- 次：夜の初回の動きを見る
- 待ち：入金と古い予定を消す

## やったこと
- 月の配分の決定を Desk の Minutes に手書きの議事録として入れた（`POST /api/minutes` → `PUT` で本文と ready）。中身は Mac の `desk/data/` だけ。
- 予算を `PUT /api/wise/budget` で12月から（月ごと3つと default）。`_saving`・`_investing` を先に取る形。
- Routine の目標（`routines` の `kind:"goal"`）を毎日・毎月で足した。毎週の分は `deleted:true`。
- 定期タスク `desk-money-daily`（毎日 19:30、Desk タスク `money-today-<日付>`、`source: money-daily`）と `desk-money-travel`（毎月28日、`money-travel-<月>`、移動費の見積もりと質問）を作った。
- Google カレンダーに毎日・毎月・3か月ごとの予定を入れた。

## 決めたこと
- PayPay 銀行の明細は Desk に取り込む仕組みがないので、毎月の確認だけにした（取り込みは機能追加になる）。
- 毎日の定期タスクは成功時にカレンダーへ記録しない（毎日増えるため）。失敗時だけ記録する。

## 中断した場所
- カレンダーの予定の削除は自動の許可で止められた。古い毎週の予定は本人が消す。

## 次の一手
- 最初の `desk-money-daily` の実行で、タスクの中身と数字が合っているかを見る。
