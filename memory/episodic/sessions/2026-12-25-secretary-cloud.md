# 2026-12-25 AI秘書：クラウドの頭・会議3分前・Claude への頼み・議事録

## ひとこと
- いま：Mac が寝ててもスマホで話せる
- 次：レトロ2とiPhoneに入れる
- 待ち：本人のスマホ登録

## やったこと
- 一度も鳴らなかった原因：FocusBlock の一日中の固定スケジュールを「集中中」と数えていた。自分で始めた集中（`type:"session"`）だけ数えるよう直した。
- スマホでの通話を Worker（Cloudflare）が考えるようにした（Claude Haiku 5.5、月15ドルの上限）。結果は D1 の outbox に置き、Mac が起きたら反映。
- 会議の3分前の電話。Mac が起きていれば Mac、寝ていれば Worker の Durable Object のアラーム（無料プランの cron は5つとも使用中だった）。
- 「Claude にやって」と言った頼みは、通話のあと Mac がネットにつながったら Terminal で Claude Code を始める。
- 通話ごとの議事録と Copy ボタン（Desk・スマホ）。Android のお知らせのボタンとキー操作。
- 本物の Worker で Haiku が答え、タスクと議事録が outbox に入るのを確認（試しの1件は ack で消した）。

## 決めたこと
- Desk の窓での通話は今までどおり Mac（Max）。スマホだけ API。
- 止まったタスクの電話は今までどおり Mac を触っているときだけ。会議の電話だけはいつでも（夜以外）。

## 残り
- 本人：Desk の Secretary →「Use on iPhone」のリンクをレトロ2（Chrome）と iPhone で開き、ホーム画面に追加 → 「Turn on call alerts」。
- 本人：Max の月100ドルの API クレジットを claude.ai の Settings → Billing で、鍵の Console 組織に結ぶ（未確認）。
- 本物の会議の3分前の電話と、Mac が寝ているときの Clock のアラームは未確認。
