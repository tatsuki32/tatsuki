# 2026-12-26 FocusBlock に Claude の一時パス

## ひとこと
- いま：Claude が自分で一時的に開ける仕組みができた
- 次：入れ替えたあと、本物で開けて閉じる
- 待ち：入れ替えのコマンドを1回（Mac のパスワード）

## やったこと
- `focusblock/daemon.py` に `/api/claude`・`/api/claudeend`、`focusctl.py` に `claude-open`・`claude-close`。
- 決まり `.claude/rules/focus-pass.md`、試験 `desk/tests/test_focus_claude.py`（4件成功）。

## 決めたこと
- 固定のスケジュールは変えず、決めたサービスだけの例外を足す（毎回の解除をなくすため）。1回10分まで。
- YouTube・漫画・大人のサイトは対象に入れない。
- パスワードも合言葉もないので、本人も同じコマンドで開けられる。止めるのは決まりと通知だけ。

## 中断した場所
- 常駐の入れ替えは root なので本人待ち。本物の Mac での動作は未確認。

## 次の一手
- `sudo bash focusblock/apply-rules.sh` のあと、開く → 閉じるを確かめる。
