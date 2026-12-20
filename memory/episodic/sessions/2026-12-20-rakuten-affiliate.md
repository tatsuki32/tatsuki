# 楽天アフィリエイトをお金の画面へ（2026-12-20）

## ひとこと
- いま：楽天の売上がお金に出る
- 次：月曜6時の自動の読み取り
- 待ち：ブログのリンクの作り直し

## やったこと
- `desk/rakuten_aff.py`（put / fail / status、view・home）と試験 `desk/tests/test_rakuten_aff.py`。
- `server.py` に `GET /api/rakuten`・`/api/rakuten/home`。
- `index.html`：お金の Overview に「Rakuten Affiliate」カード、Home に7日以内の売上の1行。
- 定期タスク `desk-rakuten-weekly`（月曜 6:00、Claude in Chrome で読む）。
- `.claude/launch.json` に `desk-rakuten-test`（4760、`RAKUTEN_DIR`）。

## 分かったこと
- 楽天アフィリエイトには個人向けのレポート API がない。画面を読むしかない。
- 注文明細の「計測ID別」に楽天ROOM が自動で出る。ブログなどは計測IDを管理画面で登録してからリンクを作り直す（手で付け足すのは禁止と画面に書いてある）。
- 買った人の属性・クッキー・リンクごとのクリックは楽天が出さない。
- フロントの `rk` は Reel Kit が使っていた。新しい部品は `rak`。
- 本人の Chrome の AdGuard が楽天のアフィリエイトのドメインを止めている。FocusBlock ではない。

## 次の一手
- 月曜の初回の結果を見る。計測ID（blog など）の登録を本人に聞く。

## 追記
- 計測ID `blog`・`ig` を登録した（本人の承認）。リンク作成画面の「計測IDを設定する」で選べる。

## 追記：楽天ROOM の作り直し（同じ夜）
- フォロワーの大きい ROOM 12個と自分の54件を比べた（ROOM の公開の `api/<番号>/collects` で読める。ログイン不要）。違いは文の長さ（82字 vs 約300字）・自分の写真・セール時期の一言・一気に投稿したこと。
- `desk/rakuten_room.py`：投稿ごとのいいねとフォロワー数を毎日1回読み、Rakuten Affiliate のカードに「Your ROOM」。フォロワー一覧の API は同じページを繰り返して数が膨らむので、数は my ROOM のページの「フォロワー N」から取る。大きい応答はサンドボックスの proxy で切れるが、本番のサーバー（サンドボックスの外）は読める。
- 戦略と54件の書き直しは Claude Docs「楽天ROOM の作り直し」。ROOM の編集は楽天のログインが要るので本人が貼る。書き直しには元の投稿にない事実を足さない（一度足しかけて消した）。
