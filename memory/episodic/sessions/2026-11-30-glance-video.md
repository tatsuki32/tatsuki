# 2026-11-30 Glance を動画の集中記録に作り替えた

## ひとこと
- いま：Glance の Video を main に入れた
- 次：本人が Set up again と9点合わせ
- 待ち：本物のカメラでの確認

## やったこと
- 要件定義（https://claude.ai/artifact/1KJSgautoDNWqpUtDfkZn1 ）を案 A〜I で見直し、おすすめ（B・C・D・E・G、H は3週目から、F は必要なら）で作った。
- 撮影アプリ `desk/app/glance.swift` を版3に：`enroll`（顔の特徴の数字）・`track`（5分、カメラ10コマ/秒・画面1コマ/秒を数字に。動画は書かない）・`activity`（一日じゅう、カメラなし）。
- `desk/glance_track.py`（視線の線形モデル、クリックと9点合わせで学ぶ、当たり方を cm で）、`desk/glance_day.py`（一日の記録、Work / Not work、きっかけ、知らせの週、メール）。
- `desk/glance.py` に video モード（1時間に2回のランダムな時刻、一言、集中 1〜5、Gmail の受信トレイに毎日のまとめ）。前の photo モードは切り替えで残した。
- `#glance` の画面を作り直し（Today・Where you look・What pulls you away・Trends・Accuracy・Apps・Settings、9点合わせの全画面）。

## 決めたこと
- 動画はファイルにしない。外に出るのは1時間に1回の画像6枚（Claude）だけで、送ったら消す。
- 比べるのは自分の過去だけ。ADHD の判定はしない。

## 確かめたこと・まだのこと
- 試験 69 本が通る（偽物のカメラと API）。試験サーバーで画面・評価・分け・モード切替・9点合わせの表示、375px で横スクロールなしを確認。
- `activity` は実物を数秒動かして1分ファイルが出るのを確認（サンドボックスではロック中と判定される）。
- 本物のカメラ（`enroll`・`track`）、Vision の数値、顔の照合のしきい値（`match_limit`）、クリックの拾い方は未確認。本人が Set up again → Register my face → Calibrate をしてから。

## 次の一手
- 本人の Mac で Set up again（許可を出し直す）→ Register my face → Calibrate。最初の数日の `log.json` の `me`（顔の距離）と Accuracy の cm を見て、しきい値と視線の式を直す。

## 追記
- 顔の登録はなくした（本人の指示：使うのは本人だけ）。顔が1つ写っていれば記録する。`face.json` があるときだけ照合する仕組みは残し、画面に「Forget my face」。
