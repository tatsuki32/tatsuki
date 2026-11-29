# 2026-11-29 Home に Reflections の入口を常に残す

## ひとこと
- いま：Home に振り返りの入口を常に出した
- 次：Mac の Home で1行を見る
- 待ち：なし

## やったこと
- 原因：振り返りの記録は全部 published で、待ち（open・draft）が0件。`rflHome` は0件のとき空を返すので、Home から入口が消えていた。メニューの「Write & reflect」には残っていた（隠しにもなっていない）。
- `desk/index.html`：`rflHome` が0件のとき「Reflections · nothing waiting · N written →」の1行（`.rflline`、`.pcline` と同じ見た目）を返す。待ちがあるときは今までどおり Home の一番上にカード。
- `desk-reflect-test`（4772）で Home の一番上に1行が出るのと、横スクロールがないのを確認。

## 決めたこと
- 待ちがあるときのカードは消せない（今までどおり）。ポップアップの回数は変えていない。

## 次の一手
- Mac の Desk の Home で1行が出ているか見る。
