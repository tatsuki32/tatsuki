# 2026-11-29 お金の画面の作り直しとレシートのボット

## ひとこと
- いま：お金の分類と To sort、レシートのボットを作った
- 次：本人がボットを作り鍵を貼る
- 待ち：ボットのトークンと許可

## やったこと
- 11月の反省文（月の上限超え）から、お金の画面を作り直した。要件定義 https://claude.ai/artifact/49jQbT766PZ1EWfQGDTGSf
- 分類を足した：航空券・宿泊・年払い・ツール（`wise_report.CATEGORIES`・`RULES`・`EXACT`）。`categories.json` に `id:<Wise id>` で1件だけの分類。
- `desk/wise_sort.py`：To sort（未分類と用途のないカフェ）、Cash の財布、予算の案、必要な収入。Overview の先頭に4枚。
- Money ボット（`lifeos/22-morning-bots/Money.js`）：レシート → Drive `Receipts/<月>` → Life Dashboard の outcome → `lifebots.apply_receipts` → `wise/receipts.json`。
- 試験：`node --test lifeos/22-morning-bots/test/`（22件）、`python3 -m unittest desk.tests.test_wise_sort desk.tests.test_lifebots`。

## 決めたこと
- 分からない店は決めつけずに聞く（To sort とボットのボタン）。不正の可能性は本人が否定してから言う。
- outcome の 金額 は USD（前の「支出_グラフ」がそのまま使える）。元の金額と通貨は右の列。
- 予算を超えた分類は色で責めない（印と「past the budget」の文字だけ。金色は使わない）。

## ハマりどころ
- 同じフォルダで別のセッションが動いていて、こちらが `git add` した分が向こうのコミット 7fb78c6 に入った。中身は正しい。別セッションと同じフォルダで作業するときは、自分の分を `GIT_INDEX_FILE` の一時 index でコミットする。
- `python3 - <<EOF` に日本語を入れると、このシェルでは「Non-UTF-8」で止まることがある。スクリプトをファイルに書いて走らせる。

## 次の一手
- 本人：@BotFather で Money ボットを作り、トークンを Apps Script の `MONEY_TOKEN` に貼る。`setup` の Google の許可で Allow。
- Claude：Money.js を Apps Script に足し、Code.js を貼り替え、新しいバージョンをデプロイ。ボットのアイコン。
- 次フェーズ：Gmail から航空券の区間と宿の泊数。
