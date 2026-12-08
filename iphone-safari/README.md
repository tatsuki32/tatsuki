# iPhone を「記事だけ」にする

2段でかける。**鍵はスクリーンタイム**（アプリも止まる・パスコードがないと外せない）、**Safari の中を削るのは Userscripts**（無料。Safari の中だけで、ほかのアプリには効かない）。

| やりたいこと | どっちでやる |
|---|---|
| 夜 20:00〜朝 5:00 は決めたアプリだけ | スクリーンタイム（休止時間） |
| 夜の Safari は Wikipedia だけ | Userscripts（夜は Safari ごと止まるので、予備） |
| SNS とアダルトを一日中ブロック | 両方（スクリーンタイムが本命、Userscripts が予備） |
| 動画を全部消す（画像は残す）。Google の動画・ショート・ショッピング・広告も消す | Userscripts |
| いいね・シェア・ランキング・おすすめを消す | Userscripts |
| ニュースは戦争・政治・災害・文化・研究・哲学・言語学と語学だけ | Userscripts |
| 押した所を消す（✂）・決めた文を入れる（✎） | Userscripts |
| Google の「他の人はこちらも検索」などのおすすめを消す | Userscripts |
| 検索の近道と、訳す・意味・論文などの道具の帯 | Userscripts |

時刻は iPhone の時計で数える。国を移っても、そこの夜 8 時から効く。

## 1. スクリーンタイム（鍵）

設定 → スクリーンタイム

1. **スクリーンタイム・パスコードを使用**：自分で決めて覚えておく（変えたいときは自分で打つ）
2. **休止時間**：「スケジュール」をオン → 20:00〜5:00 →「休止時間中にブロック」をオン
3. **常に許可**：次のアプリだけを入れる。Safari は入れない
   - 電話・メッセージ・FaceTime・マップ（最初から入っている）
   - LINE・WhatsApp・Telegram
   - タクシー（Grab など）・時計・Wikipedia・翻訳・銀行（Wise など）・メール
4. **コンテンツとプライバシーの制限** をオン → App Store、メディア、Web、およびゲーム → Web コンテンツ
   - 「成人向け Web サイトを制限」を選ぶ
   - 「許可しない」に足す：`youtube.com` `x.com` `twitter.com` `instagram.com` `facebook.com` `tiktok.com` `threads.net` `reddit.com`
5. （おすすめ）同じ画面の「App のインストール」「App の削除」も止める。Chrome を入れて抜けるのを防ぐ
6. YouTube・Instagram・X・TikTok のアプリは消す

足りないアプリは、使うたびに「常に許可」に足していけばいい。

## 2. Userscripts（削る）

1. App Store で **Userscripts**（Justin Wasack、無料）を入れる
2. アプリを開いて、スクリプトを置くフォルダを選ぶ（iCloud Drive に「Userscripts」を作る）
3. `tatsuki-focus.user.js` をそのフォルダに入れる（Mac の iCloud Drive に入れれば iPhone に届く）
4. 設定 → アプリ → Safari → 機能拡張 → Userscripts をオン →「すべての Web サイト」を「許可」

外すときは、ここのスイッチを切るだけ。

## 検索の近道

Safari の検索欄（Google）にこう打つと、その場所へ直接飛ぶ。

| 打つ | 飛ぶ先 |
|---|---|
| `t ここ` / `訳 serendipity` | Google 翻訳（日本語なら英語へ、ほかは日本語へ） |
| `t ru 本` | Google 翻訳（言語を選ぶ：ja en ru es eo vi zh ko fr ar） |
| `m serendipity` / `意味 逆鱗` | ウィクショナリー（意味と語源） |
| `w 明治維新` | Wikipedia |
| `s ADHD focus` / `論文 〜` | Google Scholar（論文） |
| `pdf Esperanto grammar` | PDF だけの検索 |

ふつうに検索したときは、結果の上に帯が出る：言語ごとの「→ 訳す」・Meaning・Wikipedia・Papers・PDF・Past year（1年以内）・Exact（そのまま一致）・English only。

## 変えたいとき

`tatsuki-focus.user.js` の上の `CONFIG` だけを直す。

- `NIGHT_FROM` / `NIGHT_TO`：夜の時間
- `NIGHT_HOME`：夜に戻す先
- `SNS`：ブロックするサイト
- `KEEP_MEDIA`：埋め込み（iframe）を消さないサイト（Google・銀行など）
- `NEWS`：ジャンルで絞るニュースのサイト
- `ALLOW_GENRES`：通すジャンルと、その目印の言葉
- `SNIPPETS`：✎ で入れる文

✂ は押すとオン（金色）。そのあと押した所が消え、そのサイトでは次からも消えたまま。✂ を長押しすると、そのサイトで消したものが全部戻る。

## 分かっている弱点

- ニュースのジャンルは、題・URL・記事の分類の言葉で見ているだけ。AI は使っていない。外れることがある
- 埋め込みを消すと崩れるサイトがある。そのときは `KEEP_MEDIA` に足す
- Google の画面は Google がよく変えるので、消し残しが出ることがある
- Userscripts は Safari の中だけ。Chrome やアプリには効かない。だからアプリはスクリーンタイムで止める
