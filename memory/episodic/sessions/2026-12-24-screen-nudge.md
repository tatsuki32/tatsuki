# 2026-12-24 Screen Nudge

## ひとこと
- いま：SNSが続くと画面がグレーに
- 次：本物のYouTubeで5分試す
- 待ち：ブラウザ操作の許可

## やったこと
- `desk/app/nudge.swift`（常駐アプリ）：前面のアプリとタブのサイト名を1秒ごとに見て、Not work が 5/10/15 分続いたらグレースケール → 暗い枠とバー → 暗く。戻ると約2秒で色が戻る。
- `desk/screen_nudge.py`：Glance の Work/Not work と組み込みの動画・SNS から rules.json を毎分書く。設定は Glance の Settings の一番上。
- グレースケールは UniversalAccess の非公開関数 `UAGrayscaleSetEnabled`。スクリーンショットには写らないので、`status.json` の `grayNow` で確かめた（オンとオフを確認）。

## 次の一手
- 本物の YouTube/X で5分。初回に macOS が「TatsukiNudge がブラウザを操作」と聞くので本人が許可する。
- 許可しないとサイトが分からず、アプリだけで判定される。
