# Claude 用の一時パスに SNS と LINE を追加（2026-12-31）

## ひとこと
- いま：Claude が自分で開けられる先を5つ追加
- 次：LINE の窓が出ない原因を見る
- 待ち：なし（反映済み、インスタは確認済み）

## やったこと
- `focusblock/daemon.py` の `CLAUDE_SERVICES` に instagram・facebook・line・x・threads を追加。固定のスケジュールと SNS の時間制限の休み中でも、Claude のパスの間だけ開く。
- 上限は前のまま（1回10分、1日60分）。YouTube・漫画・大人のサイトは入れていない。
- 決まり（`.claude/rules/focus-pass.md`）に「聞かずに開ける」を追加。

## 決定
- 頼まれた作業で FocusBlock に止まったら、Claude は許可を聞かない。

## 反映
- daemon は root で動くので `sudo bash focusblock/apply-rules.sh` が1回要る。
