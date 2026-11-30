# 2026-11-30 Menu Bar Next

## ひとこと
- いま：画面右上に次の予定とタスク
- 次：使ってみて表示を直す
- 待ち：Desk の窓を開き直す

## やったこと
- `desk/menubar.py`（`GET /api/menubar`）：今日・明日の予定と、Home の Today と同じタスク（Due today → Planned today）。
- `desk/app/menubar.swift`：メニューバーの1行（10秒ごとに予定とタスクを交互、題20文字、残りは分）、押すと今日の一覧、行で Desk のその画面。
- Desk の窓に `tatsukidesk://go/<hash>` を足した（`main.swift`・`build.sh`）。窓を開き直すまで、行を押しても Desk が前に出るだけ。
- `desk/menubar-setup.sh`（launchd `com.tatsuki.desk.menubar`）、`setup-mac.sh` から呼ぶ。

## 決めたこと
- 1行は予定とタスクを交互（本人の選択）。行を押すといつも Desk。
- 日付だけの期日（正午）は時刻がないとみなし「today／overdue」と出す。

## 残り
- 本人の目での確認（表示の幅、ほかのアプリと並んだときに隠れないか）。
