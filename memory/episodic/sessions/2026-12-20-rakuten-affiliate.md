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
