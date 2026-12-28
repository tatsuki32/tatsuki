# 2026-12-28 FocusBlock に LINE と Instagram を戻す

## ひとこと
- いま：一覧に戻して main に入れた
- 次：本人が反映のコマンドを1回走らせる
- 待ち：Mac のパスワード（本人だけ）

## やったこと
- 夜なのに LINE と Instagram が開く理由を調べた。12-25 の変更（1c9bcf0）で固定ブロックと SNS の時間制限から外れていた。抜け穴ではなかった。
- `focusblock/rules.json` の3つのスケジュール（夜・7〜15時・17〜20時）に LINE・line.me・instagram.com を戻し、`ration` に instagram.com を戻した。`CLAUDE.md` の説明も直した。
- `python3 -m unittest desk.tests.test_focus_claude` は8件とも成功。反映のあとの本物の動きは未確認。

## 決めたこと
- LINE と Instagram が開くのは 4〜7時と15〜17時だけ（本人の指示）。
- Facebook と Messenger は頼まれていないので外したまま。

## 中断した場所
- `sudo bash focusblock/apply-rules.sh` を本人が走らせるまで、本物の FocusBlock は前の決まりのまま。

## 次の一手
- 走らせたあと、夜に instagram.com と line.me が止まるかを確かめる。

## 学び
- `/api/ration` の「closed」は時間制限の一覧にあるサイトだけの話。特定のサイトが止まっているかは `rules.json` の `hosts` を見るか、実際に開いて確かめる。
- Claude の一時パスに Instagram と LINE はない。閉じている時間は Claude も開けない。
