# 2026-12-05 Learn videos（見る前に要約する YouTube）

## ひとこと
- いま：学ぶ動画の画面ができた
- 次：Gemini が空いたら要約を確認
- 待ち：Google 側の混雑（503）

## やったこと
- YouTube のブロックが Desk で抜ける理由：FocusBlock は youtube.com とその下だけを止める。Workout Board の埋め込みは youtube-nocookie.com なので通る。
- `desk/learnvid.py`・`server.py` の API・`/learn-video` コマンド・`index.html` の `#learnvids` 画面・試験 14 本。
- 本人がリンクを貼る道と、Claude が話題から探す道の2つ。どちらも要約が先、Watch で初めて再生。

## 分かったこと
- Gemini の YouTube 読み取りは、generateContent でも新しい Interactions API でも、全モデルで即 503（文章だけの呼び出しは成功）。`gemini-2.5-flash` は新しい利用者には 404。→ `waiting` で10分ごとに自動で再挑戦する形にした。
- サンドボックスの中では `security find-generic-password` が見つからないと答える（外で確かめると入っている）。

## 残り
- 本物の要約がまだ1本も成功していない。Gemini が空いたら OverSimplified Part 1（入れてある）で確かめる。
- ツールボックスへの登録（register-tool-in-toolbox）は未実施。
- `git push` は本人の Terminal から。
