# 2026-12-18 Transcribe の英会話レッスン

## ひとこと
- いま：英会話の録音から学びのレポート
- 次：本物のレッスンで1回試す
- 待ち：Docs の接続と Anki が開いていること

## やったこと
- `desk/transcribe/lesson.py` を新しく作った。録音モード English lesson（Meeting と同じ録り方、purpose lesson）。
- Claude Sonnet 5.5 が文字起こしから添削・単語・内容・米英・練習問題、Gemini が自分のマイクの音だけから発音（IPA・カタカナ）。
- Google ドキュメント（共有しない。`meetcheck.put_doc` に role None を足した）と Anki（Desk の cards/add）。
- 混雑時は10分ごとに12回まで頼み直し。議事録からは外した。
- 録音画面に Lesson report、Desk の一覧に状態。試験 12本（偽の Gemini 呼び出しも）。375px で横スクロールなし。

## 決めたこと
- 発音は Gemini、基準はアメリカ英語。送る音は自分の声だけ（無料枠は Google が改善に使う）。
- 無料枠で足りる（1時間のレッスンで約10万トークン、1日20回の上限）。

## 次の一手
- 8791 を立ち上げ直してから、本物のレッスンで録って結果を見る。
