# 浮かぶ単語カード：Meet と Zoom の間は出さない（2026-12-27）

## ひとこと
- いま：Meet と Zoom の通話中だけ止める形にした
- 次：使ってみて直す
- 待ち：なし

## やったこと
- `desk/floatcards.py` の `in_call`：前面のタブ・マイクを使うアプリ・Zoom の `CptHost` で通話を見分ける。録音中に止める決まりは外した。
- `desk/floatcards.js`：Meet と Zoom のページの中では出さない。Site Timer の写しは 0.13.1。
- Mac の `TatsukiWords` は版3。FaceTime・Slack・Discord・Skype でも出す。Teams と Webex は前のまま出さない。

## まだ
- ブラウザ版の Zoom は本物の通話中に「call」と判定するのを確認。Meet と Zoom アプリは未確認。
