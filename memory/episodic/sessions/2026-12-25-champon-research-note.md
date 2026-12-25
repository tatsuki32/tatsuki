# 2026-12-25 Champon：調べものを Desk のノート1枚に

## ひとこと
- いま：店の候補をノートに入れた
- 次：本人が地図で確かめる
- 待ち：なし

## やったこと
- Idea Ears の Build から `/champon`。要件は「アプリを作らず、調べた答えを Desk のノート1枚に」。
- 計画 → `approve` → 調べもの → `shops.json`・ノートを作るスクリプト・unittest・README → `champon check` が全部 PASS。
- 作ったものは `desk/data/champon/projects/<名前>/` だけ（個人データなので git に入れない）。コードの変更はなし。

## 決めたこと
- 道具でない依頼（調べもの）も、champon の `check` を通すために「データ（JSON）＋ノートを作る小さなスクリプト＋その試験」の形にする。
- 出典が広告・まとめ記事だけのものはノートに印を付ける。地図のリンクは API キーのいらない検索の URL（`maps/search/?api=1&query=`）。

## メモ
- サンドボックスの中からは localhost:4747 に届かない。ノートの PUT はサンドボックスの外で。
- ノートの表は Scrapbox の `table:` の下にタブ区切りの行。
