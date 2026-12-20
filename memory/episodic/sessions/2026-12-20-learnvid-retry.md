# 2026-12-20 Learn videos のやり直しと Gemini CLI の試し

## ひとこと
- いま：止まった動画が自分でやり直す
- 次：字幕の取り方を決める
- 待ち：なし

## やったこと
- Gemini CLI 0.74.1 を `~/.local/gemini-cli` に入れた（/usr/local は root のもの）。個人の Google ログインは「このクライアントはもう使えない、Antigravity へ」と断られ、動画は読めなかった。CLI を使うには API の鍵か Cloud のプロジェクトが要り、API と変わらない。
- `desk/learnvid.py`：429（無料の上限）は `QuotaError` で1時間ごとに26回まで待つ。403 は全モデルを試し、全部だめなら分かりやすい一言でエラー。
- 字幕＋Claude の逃げ道は、FocusBlock の固定ルールで youtube.com が Mac から 127.0.0.1 に向くため作れなかった。

## 次の一手
- 字幕を取るなら、Mac の外（Worker など）か字幕サービスを使う案を本人と決める。

## 追記（同じ夜）
- 要約を英語に（難しい語は IPA と日本語訳）。本物の1本で確認。
- チャンネルの見張り `desk/learnvid_channels.py`：3日に1回、go.tany.im の `/api/yt/feed` で新着を取って Learn videos に足す。Worker の `golinks/src/yt.js` は書いて試験済みだが、deploy は本人の承認待ち（自動の判定が止めた）。deploy までは見張りは全部エラーになるだけ。
- go.tany.im を deploy（本人の承認）。14チャンネルの feed が読めた。@EasyRussian は名前違いで見つからず止めた。1回目の確認で12本入った（1回12本の上限）。Gemini の無料の上限に届いているので、要約は1時間ごとのやり直しで埋まる。
