---
description: 名簿の100体から選んで働いてもらう。「/team やってほしいこと」（Claude が2〜5体選ぶ）、「/team id, id :: 依頼」（自分で選ぶ）、「/team 名簿」
---

# /team

入力：`$ARGUMENTS`

`champon/commands/team.md` を読み、上の入力を Request としてその手順のとおりに進める。名簿は `champon/roster.txt`。

- 一度に働くのは5体まで。
- 送信・投稿・支払い・予約・削除は本人がする。
- お金（`desk/wise_sync.py summary`）・議事録・ノートなど Desk のデータは、依頼に要る分だけ読む。口座（`desk/data/bank/`）は読まない。
