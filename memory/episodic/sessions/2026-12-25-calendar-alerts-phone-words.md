# 2026-12-25 Calendar の通知と、スマホの単語カード

## ひとこと
- いま：通知と単語カードを作って試験済み
- 次：deploy して朝7時すぎに実機で見る
- 待ち：deploy と Desk 再起動の OK

## やったこと
- 本人の追加の希望：Calendar を iPhone とレトロ2で見る（済み）、Calendar の通知、Google タスクと Desk を1つに（まだ考え中、OKR かも）、単語カードを Secretary のアプリにも（レトロ2対応）。
- Calendar の通知（要件定義の第3段を前倒し）
  - Worker：`calPush`（始まる10分前、場所ありは25分前。1予定1回、夜は出さない、Done と休憩は出さない）、`nextAlarm` に次の知らせの時刻、`cron` は Mac が起きていても通知だけは送る。`PUT /api/cal/alerts`（off・fix・all）、`GET /api/notice`。
  - `sw.js`：プッシュは中身なしのままなので、届いたら `/api/notice` に何の知らせかを聞く。合言葉は Cache Storage の `sec` に置く（サービスワーカーは localStorage を読めないため）。置いていない端末は今までどおり全部「電話」。
  - 画面：Calendar の右上にベル（Off／Can't-move things／Everything）。
- スマホの単語カード
  - Mac：`floatcards.phone_pool`（次の40語。Desk と同じ順、印は付けない）と `phone_acts`（スマホで出した・押した分を入れる）。`secretary.snapshot` に `words`、`relay_poll` が `kind:"words"` を回す。
  - Worker：`cleanWords`、`GET /api/words`、`POST /api/words/act`（同じ id は1回）。
  - 画面：`secretary/public/words.js`（1ファイル。下から出る板、4語、押すと英語の説明 → 日本語、OK／Got it、矢印・決定・数字 1〜4・戻る）。Secretary のホームと Calendar の両方で読み込む。メニューにオンオフ。
- 要件定義に10章を足した（作ったもの、1つにまとめる話の事実と3つの形と聞きたいこと）。

## 確かめたこと
- 試験：floatcards 22本（Phone 3本を足した）、secretary_cal 12本、secretary 29本、Worker 17本（通知4本・単語2本を足した）。
- 画面（作り物の語、375 と 240）：4語が別の言語で出る、数字キーで開く、英語 → 日本語 → 英語、矢印で OK へ、押すと次の語へ、戻るで閉じる、横スクロールなし。Secretary のホームで決定キーを押しても電話は始まらない。
- 偽の通信：電波なしの回の答えが端末に残り、次の回の前に全部届く。
- まだ：本番（D1 の上限が朝7時に戻ってから）、iPhone とレトロ2の実機、本物のプッシュ。サービスワーカーは手元で動かしていない（読んで確かめただけ）。

## 決めたこと
- 通知は最初 Off。本人がベルで選ぶ（選んだときに合言葉をサービスワーカーの届く所へ置くので、古い端末で通知が「電話」と出ることがない）。
- 通知の対象の既定の推しは「動かせない予定だけ」。全部にすると1日10件を超える。
- 単語はアプリを開いている間だけ（閉じているときのプッシュにはしない）。

## ハマった所
- `hidden` 属性は、同じ要素に `display:flex` を書くと効かない。`[hidden]{display:none}` を足す。
- 合成したキーイベント（`dispatchEvent`）ではボタンの既定の動き（Enter でクリック）は起きない。試験では数字キーと `click()` で確かめた。
- ページの `keydown` より先に受けたいときは、`window` にキャプチャで付けて `stopImmediatePropagation`。`preventDefault` しなければ Enter のクリックは生きる。

## 次の一手
- 本人の OK のあと `cd secretary && npx wrangler deploy` と Desk（4747）の再起動。朝7時すぎに `/api/words` と `/api/cal` が返るか、スマホで単語が出るか、ベルをオンにして通知が来るかを見る。
- 「1つにまとめる」は本人の答え待ち（要件定義の10-2 の3つの問い）。
