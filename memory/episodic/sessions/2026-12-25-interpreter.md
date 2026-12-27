# 2026-12-25 Secretary の通訳（Interpreter）

## ひとこと
- いま：通訳の画面と保存まで手元で動いた
- 次：公開して iPhone で速さと聞き取りを試す
- 待ち：Worker の deploy の OK

## やったこと
- 本人の希望：電話ではなく通訳。2つの言語を選び、話したら文字と訳が出る。あいまいな聞き取りと固有名詞は直す。読み上げあり。速さが大事。
- 質問の答え：話す人の切り替えはボタン2つ、エンジンは Claude Haiku だけ、夜も使える、会話は Desk に送って単語帳へ。要件定義を書いて OK をもらった。
- `secretary/src/worker.js`：`/api/interp/turn`（直す＋訳すを1回の Claude で、同期で返す）・`/words`（覚える語）・`/save`（outbox の `kind:"interp"`）。Claude を呼ぶ所を `claude()` に切り出し、電話の `ask()` はそれを使う形に。
- `secretary/public/interp.html`：言語2つ、大きなボタン2つ、吹き出し（直した文・heard・訳）、読み上げ、打ち直し、入力欄、Done → 語の一覧 → Save to Desk／Discard。ホームとメニューに入口。
- `desk/secretary.py`：`apply_interp`（会話のファイル、印の語はカード、ほかは lookups）、一覧・全文・削除。`desk/index.html` の Secretary に Conversations。

## 決めたこと
- 言語の自動判定はしない（ブラウザの音声認識は言語を先に決める必要がある）。話す人が自分の言語のボタンを押す。
- 会話に1行でもあれば言語の組は固定（保存する「自分／相手」がぶれないように）。
- 語のあった行はカードの `context`。`example` に入れると公開の「〜 words」のページに出る道があるので入れない。
- 会話の全文を残すのは本人が Save to Desk を押したときだけ。Worker は1行ごとには残さない。

## 確かめたこと
- 試験：Worker 26本（通訳4本を足した）、`desk.tests.test_secretary` 33本（Interpreter 4本を足した）。
- 手元の Worker の代わり（node で `api()` をそのまま、`FAKE_CLAUDE=1`）と headless の Chrome、偽の音声認識と偽の声：開くと自分の言語で聞く → 直した文と heard と訳 → 相手の言語の声で読む、相手のボタン、打ち直し、入力欄、キー 1 と Enter、読み込み直しても残る、Done → 語 → 1つ外して Save → outbox に1件、Discard で何も残らない、マイクが許されないと入力欄へ。375・240・1200 で横スクロールなし。
- Desk の試験サーバー：Conversations の一覧 → Open → 全文と語 → Delete。Translate の History に「Interpreter」。
- まだ：本物の Claude での速さ（目標は中央値2秒）と直し方、iPhone（ホーム画面のアプリで音声認識が動くか）、レトロ2、ベトナム語の聞き取りと声、本番（公開していない）。

## ハマった所
- Desk の試験の `_last_snap` はモジュールの中に残る。`relay_poll` を呼ぶ試験が増えると、後の試験の「最初の poll は snapshot つき」が崩れた。`Base.setUp` で 0 に戻す。
- この環境の Python 3.13 は `audioop` がなく Desk のサーバーが起きない。`python3.12` で起こす。
- `test_dayview` はこの環境の時間帯（UTC）で1本落ちる。本人の時間帯（Asia/Ho_Chi_Minh）では通る。今回の変更とは関係なし。

## 2026-12-27 エスペラントを追加
- 言語一覧の3か所（ページ・Worker・Desk）に `eo` を足した。一覧がずれないか見る試験を1本足した。
- 端末にエスペラントの音声認識と声はないので、入力は文字、訳は画面で見せる。
- 待ち：Mac で `cd ~/TatsukiDesk/secretary && npx wrangler deploy`。本物の Claude での訳の質は未確認。
