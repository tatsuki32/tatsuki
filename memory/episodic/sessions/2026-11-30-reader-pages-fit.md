# 2026-11-30 Reader の Pages を「Fit page」に

## ひとこと
- いま：PDF が1ページずつ窓いっぱいに
- 次：本物の Desk で見てもらう
- 待ち：Drive から選ぶ機能の質問

## やったこと
- `desk/index.html`：Pages に「Fit page」（既定）。1ページの高さ＝窓の高さ − 止まる道具の帯 − 余白。幅は列を超えない。`rpgSizes`・`rpgRoom`・`rpgSetFit`。
- ← → でめくると帯のすぐ下にページが来る（`--rpgtop`）。スクロールは `scroll-snap` の proximity で1ページずつ止まりやすく。
- − ＋ を押すと Fit を外して今までの拡大（`desk-pg-zoom`）に。窓の大きさが変わると測り直す。
- 試験サーバー（4771）で 4ページの試しの PDF：1024×768 で1ページが全部入ることを確認。

## 次の一手
- Google Drive から本を選ぶ機能は `/desk-feature` の流れ（質問 → 要件定義）で。
