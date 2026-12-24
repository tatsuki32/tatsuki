# 2026-12-24 浮かぶ単語カード（Floating words）

## ひとこと
- いま：3分ごとに3語が隅に浮かぶ
- 次：Chrome の拡張を読み込み直す
- 待ち：本人の使い心地

## やったこと
- 要件定義（承認済み）：https://claude.ai/artifact/FMihjmEqFb3hPzFkmD2MpT 。質問の答えで「1時間ごと」から「3分ごと・3語・IPA と意味」に変えた。
- `desk/floatcards.py`：語を選ぶ・OK（10分→7日の6段）・Got it・設定・記録。時計はサーバーに1つで、最初に取りに来た画面だけが出す。
- `desk/floatcards.js`：右下の窓（shadow DOM）。Desk・Transcribe・Site Timer 拡張（写し）で同じもの。
- Transcribe（8791）は `/floatcards.js` と API を Desk へ中継。Site Timer は 0.8.0（background の `floatRelay`）。
- 試験 `desk.tests.test_floatcards`（13本）、`desk-floatcards-test`（4758・8789）で Desk と Transcribe をブラウザで確認。

## 学んだこと
- Chrome は `-apple-system` を知らず、日本語の字体に落ちてキリル文字が間延びする。`BlinkMacSystemFont, system-ui` を先に書く。
- `.chip[aria-pressed="true"]` は Desk で白地になる。`.chip.on` と一緒に使うと文字が消える。
- launch.json の `sh -c` で `PORT=8789 … ${PORT}` と書くと、中継先が自分自身になった。ポートは数字で書く。
- 外のサイトでは CSS 変数（`--surface` など）がページのものと重なるので、窓の中は `--fw-*` だけを使い、Desk のときだけページの色を渡す。

## 残り
- 本人が chrome://extensions で Site Timer を読み込み直すまで Chrome には出ない。
- 本物のカードと本人の目での確認。
