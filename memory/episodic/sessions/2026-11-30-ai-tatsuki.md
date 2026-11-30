# 2026-11-30 AI Tatsuki の要件定義

## ひとこと
- いま：自分の声で話すAIの設計ができた
- 次：自分の声を登録して聴いてみる
- 待ち：設計を読んでOKを出す

## やったこと
- 保留メモに AI Tatsuki を書いた（1回目）。2回目で本人が「やってよ」と言ったので作ることにした。
- 要件定義を Claude Docs で作った（要件定義のリンクは parked-tools.md）。

## 決めたこと
- 声は Transcribe の Mic only の録音から10〜30秒を選び、入っている OmniVoice の参考音声の機能（`generate(ref_audio, ref_text)`）で似せる。無料・Mac の中だけ。
- OmniVoice の学習済みデータは CC-BY-NC なので、本人が使うだけ。仕事で人に見せるなら声の道具を替える。
- 頭は公開している文章と Claude の会話（本人の文だけ、個人情報を外す）から人物ノートを作る。Desk のノートと非公開ページは使わない。
- 見た目は Live2D。最初は代わりの無料モデル。
- 入口は Mac の ⌥Space の小窓と、スマホの Web（Cloudflare Tunnel＋Access）。
- 答えは Claude API（Haiku、深い話は Sonnet）。月の上限 5 ドル。

## 中断した場所
- 要件定義の承認待ち。コードはまだ書いていない。

## 次の一手
- 承認のあと、段1（声）：Transcribe の録音から候補を切り出し、OmniVoice の speak_server に参考音声で話す口を足す。
