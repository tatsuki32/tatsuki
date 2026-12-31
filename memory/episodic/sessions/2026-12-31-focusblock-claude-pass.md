# Claude 用の一時パスに SNS と LINE を追加（2026-12-31）

## ひとこと
- いま：Claude が自分で開けられる先を5つ追加
- 次：LINE の窓が出ない原因を見る
- 待ち：長く開ける機能の反映（パスワード1回）

## やったこと
- `focusblock/daemon.py` の `CLAUDE_SERVICES` に instagram・facebook・line・x・threads を追加。固定のスケジュールと SNS の時間制限の休み中でも、Claude のパスの間だけ開く。
- 上限は前のまま（1回10分、1日60分）。YouTube・漫画・大人のサイトは入れていない。
- 決まり（`.claude/rules/focus-pass.md`）に「聞かずに開ける」を追加。

## 決定
- 頼まれた作業で FocusBlock に止まったら、Claude は許可を聞かない。

## 反映
- daemon は root で動くので `sudo bash focusblock/apply-rules.sh` が1回要る。

## 夕方の追加：決めた時刻まで開ける
- 頼まれたサイトだけを1つずつ開けていたので、開け忘れが続き、そのたびにパスワードを頼んでいた。
- `/api/claudeuntil` と `focusctl.py claude-until`・`claude-shut` を足した。連絡・メール・SNS・YouTube・夜のブラウザを7日先まで開けられる。漫画と大人のサイトは入れていない。
- 今回は `rules.json` の `openUntil` に連絡・メール・SNS・YouTube を全部入れ、2027-01-01 の 23:59 まで。
- 試験は13件成功。`rules.json` で止めている連絡と SNS が全部一覧に入っているかも試験で見る。

## 学び
- 「〇〇とか」は全部のこと。言われた1つだけを開けない。
