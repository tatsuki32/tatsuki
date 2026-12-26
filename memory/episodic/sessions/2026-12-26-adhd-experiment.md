# 2026-12-26 予定と習慣の実験（1週目）

## ひとこと
- いま：通知と秘書の電話を減らした
- 次：12/29 に5分の振り返り
- 待ち：本人が1週間使う

## やったこと
- ADHD の予定・習慣の調べ物（レポートは desk/data/research/reports/、非公開）。推しは「減らす（D）＋秘書が来る（A）」。
- 1週目は設定の変更だけ。新しい機能は作らない。
  - 秘書（desk/data/secretary/settings.json）：triggers は stuck だけ、perDay 2。朝・午後のリセット・会議の3分前の電話はそのまま。
  - Mac の通知（desk/data/notify/settings.json）：task30・noon・overdue・triage・screen・nudge をオフ。
  - 振り返りは Desk のタスク（source: experiment）で 12/29・1/1・1/5。記録の表は desk/data/research/experiment/。

## 残り
- 予定の30分前の通知は、動かせない予定だけに直した（1週間で85→11件。`notify.py` の `event30Fixed`）。
- 2週目：ネイティブキャンプを台本つきで2回。

## 午後に足したもの（秘書のカレンダー）
- 休みの予定は日の行に「Day off」、返信などは「To do」、Done は★と紙吹雪、通訳は途中で言語を変えられる（本番に出した）。
- スマホから予定の追加・変更・削除・くり返し（Mac が Google カレンダーに書く。`secretary.apply_ev`）。カレンダーの上に時間帯（GMT+7 · 都市）、Mac と違えば「Mac: GMT+…」。本番は本人の許可待ち。
- 後で検討（本人「終わってから」）：予約ページ（tany.im/book）の機能を秘書アプリへ。予約のリンクは外に開ける形で、自分用と相手用を分ける。
