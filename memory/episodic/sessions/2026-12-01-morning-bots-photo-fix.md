# 2026-12-01 朝の記録ボット：写真が読めない不具合を直した

## ひとこと
- いま：写真の不具合を直し main へ
- 次：Apps Script に貼り直す
- 待ち：本人の貼り替えとデプロイ

## やったこと
- Sleep & Steps と Meals に写真を送ると、Claude が HTTP 400（`image._blob: Extra inputs are not permitted`）で断っていた。
- 原因：`lifeos/22-morning-bots/Code.js` の `photoBase64` が、ドライブ保存用の `_blob` を画像の項目に入れたまま返していた。Money ボットの `photoParts` だけは消していた。
- `photoFile`（`{image, blob}` を返す）に分け、`photoBase64` は画像の項目だけを返すようにした。
- テスト：食事と睡眠の写真で、送る項目が `type`・`source` だけかを確かめる。古いコードでは2本とも落ちる。

## 決めたこと
- Claude に渡す画像には、API の決まった項目以外を持たせない。

## 中断した場所
- main に push 済み。Apps Script はまだ古いコード。

## 次の一手
- 本人：Apps Script の `Code.js` を貼り替え →「デプロイを管理」で新しいバージョン。Inbox に残った写真は約半日のあいだ自動で読み直される。
