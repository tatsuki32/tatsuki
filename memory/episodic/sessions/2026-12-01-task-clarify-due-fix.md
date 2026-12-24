# 2026-12-01 夜のタスク整え（desk-task-clarify）

## ひとこと
- いま：夜の整えで30件できた
- 次：直した1行を main に入れる
- 待ち：なし

## やったこと
- 定期タスク `desk-task-clarify` を実行。apply は 10 件ずつ3回、合計30件。失敗なし。Web 検索はなし。
- `task_clarify.py pending` が TypeError で落ちた。原因は `due` が文字列のタスク（11/30 に Tasks の画面で直したのと同じ型の問題）。
- `desk/task_clarify.py` の `when()` を、`due` が数値のときだけ日付にするよう1行直した。

## 決めたこと
- 定期タスクはコミットしない決まりなので、直しは未コミットのまま残した。

## 次の一手
- `desk/task_clarify.py` の直しを main にコミットして push する。
