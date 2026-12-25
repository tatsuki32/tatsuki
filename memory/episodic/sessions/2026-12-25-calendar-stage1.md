# 2026-12-25 Calendar（ADHD カレンダー）第1段：今日を見る

## ひとこと
- いま：Mac では動く。スマホは D1 の上限待ち
- 次：朝7時すぎにスマホ側を確かめる
- 待ち：Rhizome Box の読み取りを減らす修正の OK

## やったこと
- 本人が見本（文字盤と道）に「これで進めて」。要件定義を Claude Doc に書いた（6段に分けた。リンクは CLAUDE.md の Calendar の段）。
- 第1段「今日を見る」を作った。
  - Mac：`desk/secretary.py` に `day()`（今日と明日の予定・時間に置いたタスク・休憩・今日のタスクの候補を1つに）、`cal_kind`・`cal_icon`（題から種類と絵）、`apply_cal`（Done・タスクを時間に置く・休憩）。`snapshot` に `day` を足し、`relay_poll` が `kind:"cal"` を `apply_cal` に回す。
  - Mac のページ：`desk/server.py` の `cal_file` が `/cal/` で同じ HTML を出す。`/api/secretary/cal` で Desk を直接読み書き。
  - クラウド：Worker に `GET /api/cal`・`POST /api/cal/act`。写しの `day` は `cleanDay` で要る項目だけに切る。
  - 画面：`secretary/public/cal.html`（見本 pick2 を移した。1ファイル、字体は同じフォルダの woff2）。Secretary のホームに Calendar のボタン。
- 試験：Python 12本（作り物のデータ）、Worker 11本、今までの Secretary 29本。画面は 375・240・1200 で横スクロールなし、コンソールのエラーなし。Done → `wins`、くじ → `slot`、明日、キー操作、電波なし → 待ち行列 → 届く、を確認。

## 決めたこと
- できることは3つ（Done・置く・休憩）だけ。予定を作る・動かすは第2段。
- スマホに出すのは題・時刻・種類・絵だけ。場所の文字と会議のリンクは Mac のページだけ。
- スマホの操作は Worker が2日持ち、Mac が新しい1日を送ったら Mac の1日が正。
- 早く終えた予定は、残りの時間を空きに戻す（輪でも「今」までしか描かない）。

## ハマった所
- サンドボックスの中で `git stash` を使うと、書けないファイル（`.claude/launch.json`）で途中で止まり、作業ファイルが HEAD に戻った。変更は stash の中に残っていたので `git show stash@{0}:<path>` で読んで書き戻した。比べたいときは stash を使わず、`git show HEAD:<path>` を別の場所に出す。
- `.claude/launch.json` は Bash からは書けない。Edit の道具で直す。
- Secretary の試験のうち手元のポートを開く2本は、サンドボックスの中では落ちる（外では通る）。
- Cloudflare の assets は `/cal.html` を `/cal` に寄せる。Mac のページかどうかは「localhost で `/cal/`（最後に /）」で見分ける。
- 長い日本語を Bash の heredoc で Python に渡すと文字が壊れることがある。記録は Write・Edit の道具で書く。

## deploy と再起動（18:40〜、本人の OK のあと）
- Worker を deploy（`npx wrangler deploy`、サンドボックスの外。npm のキャッシュに書けないため）。ページ `/cal`・字体・ホームの Calendar ボタンは本番で 200。
- Desk（4747）を `launchctl kickstart -k` で再起動。`/cal/` と `/api/secretary/cal` が本物のデータで答える（予定26・候補12）。
- スマホ側の `/api/cal` は 500。原因は Calendar ではなく、Cloudflare のアカウントが D1 の無料枠の1日の読み取り上限（500万行）を超えていたこと。`npx wrangler tail --format json` で例外の文が読めた。UTC の0時（ここでは朝7時）に戻る。その間 Secretary のスマホ側と Rhizome Box（500）が止まる。
- 何が読んでいるかは `npx wrangler d1 insights <DB> --timePeriod 1d --sort-by reads --sort-type sum --json`。Rhizome Box の「settings ページの CSS を探す」問い合わせが1回 約1,800行 × 約3,000回＝約547万行（`lower(title)` に索引がなく、毎回全ページを読む。Scrapbox の取り込みでページが増えたあと）。Secretary は1日 約2万行だけ。
- クラウドが答えないとき、画面に生のエラー番号でなく「Can't reach the plan right now…」と出すよう直して出し直した。

## 次の一手
- 朝7時（UTC 0時）すぎに、スマホ側の `/api/cal` が1日を返すか、iPhone とレトロ2の実機で見る。
- Rhizome Box の全件読みを止める（`lower(title)` の索引か、CSS を覚えておく）。直さないと次の日も同じ時刻ごろに止まる。
- 第2段（予定を作る・動かす。アプリが正本、Google は写し）の前に、作りのアイデア8つのどれが欲しいかを聞く。
