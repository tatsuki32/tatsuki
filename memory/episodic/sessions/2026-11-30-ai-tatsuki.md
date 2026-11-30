# 2026-11-30 AI Tatsuki の要件定義

## ひとこと
- いま：自分の声で話す所までできた
- 次：考え方のノートを作る
- 待ち：画面で自分の声を選んで聴く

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

- 承認のあと段1（声）を実装：`desk/aitatsuki.py`（候補の切り出し・選ぶ・話す）、OmniVoice の声 `me:<言語>`、画面 `#aitatsuki`、試験。
- 速さ：参考の声 15 秒で1文 14 秒、8 秒で約 7 秒（M 系 Mac、num_step 8）。num_step 4 なら約 4 秒だが音質は未確認。
- whisper はサンドボックスの中では GPU で落ちるので、失敗したら CPU（`-ng`）でやり直す。

## 中断した場所
- 段1 は main に入った。本物の 4747 で本人がまだ声を選んでいない。

## 次の一手
- 段2：人物ノート（公開文章と Claude の会話の本人の文から、個人情報を外して Claude がまとめる。本人が読んで直す）。
