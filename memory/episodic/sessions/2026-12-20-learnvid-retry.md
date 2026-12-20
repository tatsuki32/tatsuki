# 2026-12-20 Learn videos のやり直しと Gemini CLI の試し

## ひとこと
- いま：止まった動画が自分でやり直す
- 次：字幕の取り方を決める
- 待ち：なし

## やったこと
- Gemini CLI 0.74.1 を `~/.local/gemini-cli` に入れた（/usr/local は root のもの）。個人の Google ログインは「このクライアントはもう使えない、Antigravity へ」と断られ、動画は読めなかった。CLI を使うには API の鍵か Cloud のプロジェクトが要り、API と変わらない。
- `desk/learnvid.py`：429（無料の上限）は `QuotaError` で1時間ごとに26回まで待つ。403 は全モデルを試し、全部だめなら分かりやすい一言でエラー。
- 字幕＋Claude の逃げ道は、FocusBlock の固定ルールで youtube.com が Mac から 127.0.0.1 に向くため作れなかった。

## 次の一手
- 字幕を取るなら、Mac の外（Worker など）か字幕サービスを使う案を本人と決める。
