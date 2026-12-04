# 2026-12-04 Rhizome Box の限定リンク

## ひとこと
- いま：限定リンクを main に入れた
- 次：D1 の列追加と Worker の公開
- 待ち：公開の作業（Mac で）

## やったこと
- 公開範囲を Public / Link only / Private の3つに。列 `pages.share`、`PUT /_/api/page/<id>/visibility`、`/s/<share>` と `/s/<share>/files/<名前>`。
- 画面はページ上の3つのボタンと、Link only のときのリンク欄（Copy link・New link）。共有ボタンは Link only なら秘密のリンクを使う。
- 試験 `link only: ...` を追加（43件すべて通過）。375px と 1200px で見た。375px の横はみ出しは前からのヘッダーの「?」ボタン（今回の変更ではない）。

## 次の一手
1. `cd rhizomebox && npx wrangler d1 execute rhizomebox --remote --file migrations/2026-12-04-share.sql`
2. `npx wrangler deploy`（1 より前に出すと列がなくてページの保存が失敗する）
