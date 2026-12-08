# 2026-12-08 tafer の企画一覧

## ひとこと
- いま：企画一覧を main に入れた
- 次：Mac で Ideas タブを使う
- 待ち：本物の予約で状態が進むか

## やったこと
- `desk/post_ideas.py`（ideas.json、GET/POST/PATCH /api/ideas、つないだ投稿から状態を前へだけ進める）。
- Post Studio に Ideas タブ（Enter で追加、状態の絞り込み、行の詳細をその場で編集、Make a post → Open post）。
- 運用シートの21件＋No.22 を Mac のデータに取り込み（案は書かない）。
- Post Stats が Post Studio と同じ関数名（psLoad・psView・wirePs・S.ps）を使い、後に定義された方が勝って #post が Post Stats の中身になっていた。Post Stats 側を pst に改名。
- psOpen の2秒ごとの読み直しがタブを New に戻していたので、読み直しのときはタブを変えないようにした。

## 確かめたこと
- 試験サーバー 4796：22件が出る、Enter で1件増える、Make a post で postId が付き Open post に変わる、予約中の投稿で Scheduled、削除は deleted:true で残る。単体試験2本。
