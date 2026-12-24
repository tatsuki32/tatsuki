# 2026-12-24 AI秘書からの電話

## ひとこと
- いま：Mac の着信と通話が動いた
- 次：iPhone を公開するか本人に聞く
- 待ち：secretary_setup.sh の OK

## やったこと
- 要件定義（Claude Docs）を書いて承認をもらった。電話番号なし、Desk の窓に「鬼から電話」風の着信画面。
- `desk/secretary.py`：かける理由（止まった・期日超え・Replies・昼に未着手）、かけてよいとき（月火木金 8〜17時、2分以内に操作、Claude が画面を動かしていない、会議・録音・集中でない、1日3回・2時間あけ）、通話（Haiku の構造化出力で言うこと・足すタスク）、要約だけ残す。
- `desk/index.html`：`#callOv`（render の外の層）、`#secretary` の画面、Home の不在着信の1行。
- `secretary/`：iPhone の Web アプリと Worker（D1 で文字だけ中継、中身なしの Web Push）。`desk/secretary_setup.sh`。
- 試験サーバー `desk-secretary-test`（4757）で、着信 → 出る → 話す → タスク追加 → 切る → 要約、まで確認。

## 決めたこと
- 本人の決まり「Mac を動かしているときだけ、Claude が動かしているときは鳴らさない」→ HID の操作2分以内＋作業記録の tool_use（computer use・Claude in Chrome、見るだけの道具は除く）。
- iPhone も鳴らすのは既定オン（本人の選択）。
- Claude の鍵は Worker に置かない。iPhone の通話も Mac が考える（Mac が寝ていると話せない）。

## 残り
- iPhone の公開（`bash desk/secretary_setup.sh`）は本人の OK 待ち。
- 本物のマイクでの通話（この worktree には音声エンジンがない）と、Premium の日本語の声。
