# 2026-12-25 ADHD向けアプリの比較（Champon、Idea Ears から）

## ひとこと
- いま：比較ノートと試すタスクを作った
- 次：本人が1日ずつ5つ試す
- 待ち：試した一言（1/7 に1つ選ぶ）

## やったこと
- Champon の `adhd-calendar-research`：PLAN.md → approve → Desk のノート「ADHDアプリ比較」（表・盗む3つの案・無料の範囲・試した一言の欄・出典）と、試用タスク5件＋「1つ選ぶ」1件を PUT で入れた。コードの変更なし（データだけ、`desk/data/champon/projects/` に make_note.py・check_note.py）。
- champon check は全部 PASS。

## 決めたこと
- 比べる相手は今の Desk（Day・Later・clear・責めない通知はもうある）。モックの「Desk にない」は古かった。
- 盗む案：今日の予定の詰め込みすぎ表示／残りを一押しでずらす／次の枠の5分前の静かな知らせ。

## メモ
- Desk のノートには `#note/<id>` の直リンクがない（`#notes` を開いて題で探す）。
- Idea Ears の Build は champon.json のないフォルダを先に作るので、`champon.py new` は「already exists」で止まる。`put` で champon.json を作って続けた。
