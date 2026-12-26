# 2026-12-26 朝の確認（通話・ジョセフ・Calendar）

## ひとこと
- いま：通話とジョセフは本番で動いている
- 次：朝7時すぎにスマホの Calendar を確認
- 待ち：次の5つを作る OK

## 確かめたこと（04:55、Mac の時計）
- main と GitHub は同じ（未コミットなし）。最後は b37265e。
- Secretary の Worker は本番の版 2b8f1f49。通話の画面に「Talk to Joseph」「Today: private」が出る。
- Desk（4747）・Transcribe（8791）・Mac の `/cal/` は動いている。
- 通話「Call 22:48」は文字起こし → 議事録 → Google ドキュメント → 自分宛てメールまで届いた。
  「Call 22:27」は中身が空（マイクが切れていた時間）なので議事録の本文はない。
- 本番の部屋は1つ（Try the call）、録音の切れは残っていない。

## まだ確かめていないこと
- スマホの Calendar・通知・単語カード：D1 の1日の上限が戻る 12-26 の 07:00 から。
- 主催者の端末で全員の声を録る流れ（本番の通話 → Mac の `rec_tick` → 議事録）は、本物の通話でまだ。
  次の通話を主催者で開き、2人以上で話して Leave → 2〜5分後に Minutes に「Call MM-DD HH:MM」が出れば成功。
- ジョセフの声の聞き取りと渋い声：iPhone・レトロ2・Mac の Chrome の実機で。

## 次に作る5つ（本人の OK 待ち）
1. カレンダーの予定に自分の通話リンク（Google Meet のように）
2. 5分ごとのまとめを Mac が作り、通話とジョセフに渡す（5c）
3. 中継（TURN）の合言葉を入室後に渡し、部屋を閉じたら止める
4. 別々の回線同士のつながる速さ
5. 本物の通話で議事録まで通しで確認

## 追記：秘書アプリを1つに（同じ日）
- 下の5つのタブ（Today・Calendar・Tasks・Routine・Me）。タスクはスマホで全部の欄を直せる（`desk/secretary_tasks.py`・`secretary/src/tasks.js`）。
- Routine は `secretary/public/routine/` へ引っ越し。同期は Worker の `/routine/api/sync`、前と同じ KV。
- Mac 版 `Secretary.app`（`/app/`、Desk を直接読む）。
- 予定から作った通話リンクを Google の予定へ（`gcal_link`）。通話の5分ごとのまとめ（`desk/call_summary.py`）。
- 中継の合言葉は入室後の welcome で渡し、リンクを消すと取り消す（`src/ice.js`）。
- 本番の公開は本人の OK 待ち（Secretary の Worker と、前の Routine の Pages の転送）。
