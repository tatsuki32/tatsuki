# 2026-12-25 FocusBlock の固定ブロックから Facebook・Instagram・LINE を外す

## ひとこと
- いま：3つのブロックを外した
- 次：本人が apply-rules を走らせる
- 待ち：Messenger も外すか

## やったこと
- `focusblock/rules.json` から `facebook.com`・`instagram.com`・`line.me` と LINE のアプリを、夜（20:00〜4:00）とメッセージの時間（7〜15時・17〜20時）のスケジュールから外した。
- SNS の `ration`（5分使って10分休み）から Facebook と Instagram を外し、Facebook の例外の一覧も空にした。

## 決めたこと
- Messenger（アプリと messenger.com）は「fb」に入るか分からないので残した。

## 中断した場所・次の一手
- 固定のルールなので、本人が `sudo bash focusblock/apply-rules.sh`（Mac のパスワード）を走らせるまで効かない。
