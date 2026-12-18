# 2026-12-18 タブ・検索・勉強時間・ホームのまとめ

## ひとこと
- いま：4つとも main に
- 次：Mac で使って直す
- 待ち：なし

## やったこと
- タブ（`desk/tabs.py`・index.html の `tabsModule`）：上限50。`pinned`・`seen`（最後に見た時刻）・`closed`（最近閉じた20）・`auto`（30・60・120分か0=閉じない、既定60）を保存。1分ごとに、見ていないタブ（今のタブとピン留めは除く）を閉じ、「Restore」つきの1行。右クリックで Pin・Duplicate・Close others・Close to the right。「∨」で全タブの一覧（絞り込み・最近閉じたタブ・自動で閉じる時間）。⌘⇧T で戻す、⌘⇧A で一覧、⌘1〜9。多いと題を隠して絵文字だけ（今のタブは題を残す）。50枚目は一番長く見ていないタブを閉じて開く。
- 検索：入力中に候補8件（↑↓・Enter）、空のときは最近の検索10件（×で消す、端末の `desk-qhist`）とよく開く画面5つ（`/api/usage`）。全部の語が合うものが先、一部だけ合うものは「Close matches」。4文字以上の語は1文字違いも拾う（`lev1`）。画面（VIEWS と `FDESC`）も検索に入る。索引はデータが変わったときだけ作り直す（`SIDX`）。
- 勉強時間（`desk/study_time.py`）：画面時間（knowledgeC とタブの記録）から、勉強のサイトとアプリ（`screentime/study.json`、初めは nativecamp.net・Anki など）の分を足す。Mac だけ。Study & Screen Time の画面に「Study on this Mac」と7日の棒、リストの編集。手で書いた Study log とは足さずに並べる。`GET /api/studytime`、`PUT /api/studytime/settings`。
- ホームのまとめ（`desk/home_summary.py`）：Home の Today の上に8枚のタイル（昨日と今月の支出・今日の予定・睡眠・食事・昨日買ったもの・今日書いたノート・進行中のタスク・勉強）。`GET /api/summary`。数え方は「昨日の記録」メールと同じ関数。

## 気づいたこと
- index.html はクラス名と関数名がぶつかりやすい（`stLoad` と `.stbar` は既にあった）。新しい部品は grep してから名前を決める。
- この環境の Python 3.13 には `audioop` がなく server.py が起動しない。試すときは `pip install audioop-lts`。

## 次の一手
- 本物の Wise・画面時間で、タイルと勉強の分が合っているかを本人に見てもらう。
